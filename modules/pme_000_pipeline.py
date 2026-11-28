# pme_000_pipeline.py

from __future__ import annotations

import logging
import shutil
import tempfile
import uuid
from pathlib import Path
from typing import Any, Dict, Optional

import duckdb

from .pme_010_importacao_limpeza import import_and_clean
from .pme_020_calculo_indicadores import calculate_indicators
from .pme_030_relatorios_excel import generate_excel_report
from .pme_040_envio_email import send_blocked_email, send_report_email
from .translation import normalize_lang, t

logger = logging.getLogger("alonissos_compraspme.pipeline")


def run_pme_pipeline(
    *,
    client_id: str,
    recipient_email: str,
    input_files: Dict[str, Any],
    lang: str = "pt",
    send_email: bool = True,
) -> Dict[str, Any]:
    """
    Orquestrador principal do módulo Compras PME (pme_000_pipeline.py).
    Cria um diretório temporário e um banco DuckDB isolado por execução,
    chama sequencialmente os módulos:
      1. pme_010_importacao_limpeza (import_and_clean)
      2. pme_020_calculo_indicadores (calculate_indicators)
      3. pme_030_relatorios_excel (generate_excel_report)
      4. pme_040_envio_email (send_blocked_email / send_report_email)
    E remove todos os arquivos e o banco DuckDB temporário no bloco `finally`.
    """
    resolved_lang = normalize_lang(lang)
    safe_client_id = (client_id or "default_client").strip()
    safe_email = (recipient_email or "").strip()

    run_id = uuid.uuid4().hex[:10]
    work_dir = Path(tempfile.mkdtemp(prefix=f"pme_run_{safe_client_id}_{run_id}_"))
    db_path = work_dir / f"compraspme_{safe_client_id}_{run_id}.duckdb"
    excel_filename = t("excel_filename", resolved_lang)
    excel_path = work_dir / excel_filename

    conn: Optional[duckdb.DuckDBPyConnection] = None

    logger.info(t("pipeline_started", resolved_lang, client_id=safe_client_id))

    try:
        conn = duckdb.connect(database=str(db_path), read_only=False)

        # 1. Importação e limpeza posicional dos 3 arquivos (Pedidos, Entregas e Leadtime)
        import_summary = import_and_clean(
            conn=conn,
            input_files=input_files,
            lang=resolved_lang,
            client_id=safe_client_id,
            work_dir=work_dir,
        )

        # 2. Cálculo de indicadores (FLT vs. SLT sem penalizar fornecedor por SLT)
        indicators = calculate_indicators(
            conn=conn,
            lang=resolved_lang,
            client_id=safe_client_id,
        )

        period_label = str(indicators.get("period_label") or "-")

        # 3. Bloqueio por falta de leadtime válido para alguma combinação Fornecedor + SKU
        if indicators.get("blocked_missing_leadtime"):
            missing_pairs = indicators.get("missing_leadtime_pairs") or []
            email_sent = False
            if send_email and safe_email:
                send_blocked_email(
                    to=safe_email,
                    missing_pairs=missing_pairs,
                    lang=resolved_lang,
                    client_id=safe_client_id,
                    is_error=True,
                )
                email_sent = True

            return {
                "status": "blocked_missing_leadtime",
                "client_id": safe_client_id,
                "lang": resolved_lang,
                "period_label": period_label,
                "missing_leadtime_count": len(missing_pairs),
                "missing_leadtime_pairs": [
                    {"supplier": sup, "sku": sku} for sup, sku in missing_pairs
                ],
                "email_sent": email_sent,
                "message": t("error_missing_leadtime_title", resolved_lang),
            }

        # 4. Geração do relatório Excel (supplier_performance.xlsx) com gráfico
        generate_excel_report(
            conn=conn,
            output_path=excel_path,
            lang=resolved_lang,
            client_id=safe_client_id,
        )

        # 5. Envio do relatório por e-mail via Resend
        email_sent = False
        if send_email and safe_email:
            send_report_email(
                to=safe_email,
                attachment_path=excel_path,
                period_label=period_label,
                lang=resolved_lang,
                client_id=safe_client_id,
                is_error=False,
            )
            email_sent = True

        logger.info(t("pipeline_completed", resolved_lang))

        return {
            "status": "ok",
            "client_id": safe_client_id,
            "lang": resolved_lang,
            "period_label": period_label,
            "orders_count": import_summary.get("orders_count", 0),
            "deliveries_count": import_summary.get("deliveries_count", 0),
            "leadtimes_count": import_summary.get("leadtimes_count", 0),
            "total_orders": indicators.get("total_orders", 0),
            "desempenho_global_pct": indicators.get("desempenho_global_pct", 0.0),
            "otd_pct": indicators.get("otd_pct", 0.0),
            "inq_pct": indicators.get("inq_pct", 0.0),
            "efetividade_planejamento_pct": indicators.get("efetividade_planejamento_pct", 0.0),
            "report_filename": excel_filename,
            "email_sent": email_sent,
            "message": t("pipeline_completed", resolved_lang),
        }

    except Exception as exc:
        err_msg = str(exc).strip() or exc.__class__.__name__
        logger.exception(t("pipeline_failed", resolved_lang, error=err_msg))
        return {
            "status": "error",
            "client_id": safe_client_id,
            "lang": resolved_lang,
            "message": t("pipeline_failed", resolved_lang, error=err_msg),
        }

    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass
        if work_dir.exists():
            shutil.rmtree(work_dir, ignore_errors=True)


# Alias para manter compatibilidade caso algum ponto chame run_master_pipeline
run_master_pipeline = run_pme_pipeline
