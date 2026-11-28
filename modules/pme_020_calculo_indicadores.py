# pme_020_calculo_indicadores.py

from __future__ import annotations

import logging
from typing import Any, Dict, List, Tuple

import duckdb

from .translation import normalize_lang, t

logger = logging.getLogger("alonissos_compraspme.calculo_indicadores")


def calculate_indicators(
    conn: duckdb.DuckDBPyConnection,
    lang: str = "pt",
    client_id: str = "",
) -> Dict[str, Any]:
    """
    Calcula os indicadores de desempenho de fornecedores e efetividade de planejamento
    a partir das tabelas stg_pedidos e stg_leadtimes no banco DuckDB isolado da execução,
    alinhado à estrutura analítica do Compras PME e à regra de não penalizar o fornecedor
    por pedidos SLT (Short Lead Time).

    Regras principais:
    1. Classificação de cada linha de pedido em FLT (Full Lead Time: prazo planejado >= leadtime
       contratado do fornecedor para o SKU) vs. SLT (Short Lead Time: prazo planejado < leadtime).
    2. Valida se toda combinação distinta (supplier_key, sku) presente em stg_pedidos
       possui um leadtime válido (> 0) em stg_leadtimes. Se faltar alguma, grava em
       leadtime_faltante e retorna blocked_missing_leadtime=True com missing_leadtime_pairs
       para bloqueio e envio do e-mail de alerta pelo master pipeline.
    3. O desempenho do fornecedor (linhas atendidas, % de desempenho / OTIF / OTD / INQ e atraso médio)
       é calculado exclusivamente sobre os pedidos FLT, sem penalizar o fornecedor por pedidos SLT.
    4. Gera no DuckDB as tabelas correspondentes às abas e gráficos do relatório:
       - leadtime_faltante
       - fct_pedidos_indicadores
       - desempenho_global_forn
       - desempenho_mes_forn
       - planejamento_global
       - planejamento_mes
       - resumo_executivo
    """
    resolved_lang = normalize_lang(lang)

    # 1. Levanta pares Fornecedor + SKU sem leadtime válido (> 0)
    conn.execute("DROP TABLE IF EXISTS leadtime_faltante")
    conn.execute(
        """
        CREATE TABLE leadtime_faltante AS
        WITH distinct_pairs AS (
            SELECT DISTINCT
                TRIM(supplier_key) AS supplier_key,
                MAX(TRIM(supplier_code)) AS codigo_fornecedor,
                MAX(TRIM(supplier_name)) AS nome_fornecedor,
                TRIM(sku) AS codigo_produto
            FROM stg_pedidos
            WHERE COALESCE(TRIM(supplier_key), '') <> ''
              AND COALESCE(TRIM(sku), '') <> ''
            GROUP BY TRIM(supplier_key), TRIM(sku)
        ),
        valid_lt AS (
            SELECT
                TRIM(supplier_key) AS supplier_key,
                TRIM(sku) AS sku,
                MAX(leadtime_days) AS leadtime_days
            FROM stg_leadtimes
            WHERE COALESCE(TRIM(supplier_key), '') <> ''
              AND COALESCE(TRIM(sku), '') <> ''
              AND leadtime_days IS NOT NULL
              AND leadtime_days > 0
            GROUP BY TRIM(supplier_key), TRIM(sku)
        )
        SELECT
            dp.supplier_key,
            COALESCE(NULLIF(dp.codigo_fornecedor, ''), dp.supplier_key) AS codigo_fornecedor,
            COALESCE(NULLIF(dp.nome_fornecedor, ''), dp.supplier_key) AS nome_fornecedor,
            dp.codigo_produto,
            COALESCE(lt.leadtime_days, 0) AS leadtime_dias
        FROM distinct_pairs dp
        LEFT JOIN valid_lt lt
            ON dp.supplier_key = lt.supplier_key
           AND dp.codigo_produto = lt.sku
        WHERE lt.leadtime_days IS NULL OR lt.leadtime_days <= 0
        ORDER BY nome_fornecedor, dp.codigo_produto
        """
    )

    missing_rows = conn.execute(
        """
        SELECT nome_fornecedor, codigo_produto
        FROM leadtime_faltante
        ORDER BY nome_fornecedor, codigo_produto
        """
    ).fetchall()

    missing_pairs: List[Tuple[str, str]] = [(str(r[0]), str(r[1])) for r in missing_rows]
    if missing_pairs:
        logger.warning(
            "Leadtime ausente detectado (%s): %d combinações Fornecedor+SKU sem leadtime válido.",
            client_id or "default",
            len(missing_pairs),
        )
        return {
            "blocked_missing_leadtime": True,
            "missing_leadtime_pairs": missing_pairs,
            "period_label": "-",
        }

    # Rótulos traduzidos para status e sim/não
    st_on_time = t("status_no_prazo", resolved_lang)
    st_late = t("status_atrasado", resolved_lang)
    st_early = t("status_antecipado", resolved_lang)

    st_in_full = t("status_completo", resolved_lang)
    st_partial = t("status_parcial", resolved_lang)
    st_over = t("status_excedente", resolved_lang)

    st_yes = t("status_otif_sim", resolved_lang)
    st_no = t("status_otif_nao", resolved_lang)

    # 2. Tabela fato de pedidos com classificação FLT vs. SLT e indicadores (sem penalizar fornecedor por SLT)
    conn.execute("DROP TABLE IF EXISTS fct_pedidos_indicadores")
    conn.execute(
        """
        CREATE TABLE fct_pedidos_indicadores AS
        WITH lt_dedup AS (
            SELECT
                TRIM(supplier_key) AS supplier_key,
                TRIM(sku) AS sku,
                MAX(leadtime_days) AS leadtime_days
            FROM stg_leadtimes
            WHERE leadtime_days IS NOT NULL AND leadtime_days > 0
            GROUP BY TRIM(supplier_key), TRIM(sku)
        ),
        base AS (
            SELECT
                p.row_num,
                TRIM(p.supplier_key) AS supplier_key,
                COALESCE(NULLIF(TRIM(p.supplier_code), ''), TRIM(p.supplier_key)) AS codigo_fornecedor,
                COALESCE(NULLIF(TRIM(p.supplier_name), ''), TRIM(p.supplier_key)) AS nome_fornecedor,
                TRIM(p.sku) AS sku,
                TRIM(p.po_number) AS po_number,
                p.issue_date,
                lt.leadtime_days,
                COALESCE(
                    p.expected_delivery_date,
                    CASE
                        WHEN p.issue_date IS NOT NULL AND lt.leadtime_days IS NOT NULL
                        THEN p.issue_date + CAST(lt.leadtime_days AS INTEGER)
                        ELSE NULL
                    END
                ) AS expected_delivery_date,
                p.actual_delivery_date,
                COALESCE(p.ordered_qty, 0.0) AS ordered_qty,
                COALESCE(p.delivered_qty, 0.0) AS delivered_qty
            FROM stg_pedidos p
            INNER JOIN lt_dedup lt
                ON TRIM(p.supplier_key) = lt.supplier_key
               AND TRIM(p.sku) = lt.sku
        ),
        classified AS (
            SELECT
                *,
                CASE
                    WHEN issue_date IS NOT NULL AND expected_delivery_date IS NOT NULL
                    THEN DATE_DIFF('day', issue_date, expected_delivery_date)
                    ELSE leadtime_days
                END AS planned_leadtime_days,
                CASE
                    WHEN issue_date IS NOT NULL
                     AND expected_delivery_date IS NOT NULL
                     AND DATE_DIFF('day', issue_date, expected_delivery_date) < leadtime_days
                    THEN 0
                    ELSE 1
                END AS is_flt,
                CASE
                    WHEN issue_date IS NOT NULL
                     AND expected_delivery_date IS NOT NULL
                     AND DATE_DIFF('day', issue_date, expected_delivery_date) < leadtime_days
                    THEN 1
                    ELSE 0
                END AS is_slt,
                CASE
                    WHEN actual_delivery_date IS NOT NULL AND expected_delivery_date IS NOT NULL
                    THEN DATE_DIFF('day', expected_delivery_date, actual_delivery_date)
                    ELSE NULL
                END AS delay_days,
                COALESCE(
                    STRFTIME(expected_delivery_date, '%Y-%m'),
                    STRFTIME(issue_date, '%Y-%m'),
                    'N/A'
                ) AS ano_mes
            FROM base
        ),
        evaluated AS (
            SELECT
                *,
                CASE
                    WHEN actual_delivery_date IS NOT NULL
                     AND expected_delivery_date IS NOT NULL
                     AND actual_delivery_date <= expected_delivery_date
                    THEN 1
                    ELSE 0
                END AS is_otd,
                CASE
                    WHEN ordered_qty > 0 AND ABS(delivered_qty - ordered_qty) <= 1e-9
                    THEN 1
                    ELSE 0
                END AS is_inq,
                CASE
                    WHEN actual_delivery_date IS NOT NULL
                     AND expected_delivery_date IS NOT NULL
                     AND actual_delivery_date <= expected_delivery_date
                     AND ordered_qty > 0
                     AND ABS(delivered_qty - ordered_qty) <= 1e-9
                    THEN 1
                    ELSE 0
                END AS is_atendido
            FROM classified
        )
        SELECT
            row_num,
            supplier_key,
            codigo_fornecedor,
            nome_fornecedor,
            sku,
            po_number,
            issue_date,
            leadtime_days,
            planned_leadtime_days,
            CASE WHEN is_flt = 1 THEN 'FLT' ELSE 'SLT' END AS tipo_pedido,
            is_flt,
            is_slt,
            expected_delivery_date,
            actual_delivery_date,
            ordered_qty,
            delivered_qty,
            COALESCE(delay_days, 0) AS delay_days,
            is_otd,
            is_inq,
            is_atendido,
            -- Fornecedor só é avaliado/penalizado em pedidos FLT; SLT não penaliza o fornecedor
            CASE WHEN is_flt = 1 THEN 1 ELSE 0 END AS avaliado_fornecedor,
            CASE WHEN is_flt = 1 AND is_atendido = 1 THEN 1 ELSE 0 END AS atendido_flt,
            CASE WHEN is_flt = 1 AND is_otd = 1 THEN 1 ELSE 0 END AS otd_flt,
            CASE WHEN is_flt = 1 AND is_inq = 1 THEN 1 ELSE 0 END AS inq_flt,
            CASE
                WHEN actual_delivery_date IS NULL OR expected_delivery_date IS NULL THEN ?
                WHEN actual_delivery_date = expected_delivery_date THEN ?
                WHEN actual_delivery_date < expected_delivery_date THEN ?
                ELSE ?
            END AS status_prazo,
            CASE
                WHEN delivered_qty = 0 AND ordered_qty > 0 THEN ?
                WHEN ABS(delivered_qty - ordered_qty) <= 1e-9 THEN ?
                WHEN delivered_qty < ordered_qty THEN ?
                ELSE ?
            END AS status_quantidade,
            CASE
                WHEN is_slt = 1 THEN 'SLT'
                WHEN is_atendido = 1 THEN ?
                ELSE ?
            END AS status_otif,
            ano_mes
        FROM evaluated
        ORDER BY ano_mes ASC, nome_fornecedor ASC, po_number ASC, sku ASC
        """,
        [
            st_late,
            st_on_time,
            st_early,
            st_late,
            st_partial,
            st_in_full,
            st_partial,
            st_over,
            st_yes,
            st_no,
        ],
    )

    # 3. Planejamento_Global (espelha a aba Planejamento_Global)
    conn.execute("DROP TABLE IF EXISTS planejamento_global")
    conn.execute(
        """
        CREATE TABLE planejamento_global AS
        SELECT
            codigo_fornecedor,
            MAX(nome_fornecedor) AS nome_fornecedor,
            SUM(is_flt) AS pedido_FLT,
            SUM(is_slt) AS pedido_SLT,
            COUNT(*) AS pedidos_colocados_total,
            CASE
                WHEN COUNT(*) > 0 THEN CAST(SUM(is_flt) AS DOUBLE) / COUNT(*)
                ELSE 0.0
            END AS efetividade_planejamento
        FROM fct_pedidos_indicadores
        GROUP BY codigo_fornecedor
        ORDER BY codigo_fornecedor ASC
        """
    )

    # 4. Planejamento_Mes (espelha a aba Planejamento_Mes)
    conn.execute("DROP TABLE IF EXISTS planejamento_mes")
    conn.execute(
        """
        CREATE TABLE planejamento_mes AS
        SELECT
            codigo_fornecedor,
            MAX(nome_fornecedor) AS nome_fornecedor,
            SUM(is_flt) AS pedido_FLT,
            SUM(is_slt) AS pedido_SLT,
            ano_mes,
            COUNT(*) AS pedidos_colocados_total,
            CASE
                WHEN COUNT(*) > 0 THEN CAST(SUM(is_flt) AS DOUBLE) / COUNT(*)
                ELSE 0.0
            END AS efetividade_planejamento
        FROM fct_pedidos_indicadores
        GROUP BY codigo_fornecedor, ano_mes
        ORDER BY codigo_fornecedor ASC, ano_mes ASC
        """
    )

    # 5. Desempenho_Global_Forn (calculado sobre pedidos FLT, sem penalizar por SLT)
    conn.execute("DROP TABLE IF EXISTS desempenho_global_forn")
    conn.execute(
        """
        CREATE TABLE desempenho_global_forn AS
        SELECT
            codigo_fornecedor,
            MAX(nome_fornecedor) AS nome_fornecedor,
            SUM(avaliado_fornecedor) AS qtde_linhas_pedidas,
            SUM(atendido_flt) AS qtde_linhas_atendidas,
            CASE
                WHEN SUM(avaliado_fornecedor) > 0
                THEN CAST(SUM(atendido_flt) AS DOUBLE) / SUM(avaliado_fornecedor)
                ELSE 0.0
            END AS desempenho_fornecedor,
            CASE
                WHEN SUM(avaliado_fornecedor) > 0
                THEN ROUND(100.0 * SUM(otd_flt) / SUM(avaliado_fornecedor), 2)
                ELSE 0.0
            END AS otd_pct,
            CASE
                WHEN SUM(avaliado_fornecedor) > 0
                THEN ROUND(100.0 * SUM(inq_flt) / SUM(avaliado_fornecedor), 2)
                ELSE 0.0
            END AS inq_pct,
            CASE
                WHEN SUM(avaliado_fornecedor) > 0
                THEN ROUND(100.0 * SUM(atendido_flt) / SUM(avaliado_fornecedor), 2)
                ELSE 0.0
            END AS otif_pct,
            ROUND(
                COALESCE(
                    AVG(CASE WHEN is_flt = 1 AND delay_days > 0 THEN CAST(delay_days AS DOUBLE) END),
                    0.0
                ),
                2
            ) AS atraso_medio_dias
        FROM fct_pedidos_indicadores
        GROUP BY codigo_fornecedor
        ORDER BY codigo_fornecedor ASC
        """
    )

    # 6. Desempenho_Mes_Forn (calculado por fornecedor e ano_mes sobre pedidos FLT)
    conn.execute("DROP TABLE IF EXISTS desempenho_mes_forn")
    conn.execute(
        """
        CREATE TABLE desempenho_mes_forn AS
        SELECT
            codigo_fornecedor,
            MAX(nome_fornecedor) AS nome_fornecedor,
            ano_mes,
            SUM(avaliado_fornecedor) AS qtde_linhas_pedidas,
            SUM(atendido_flt) AS qtde_linhas_atendidas,
            CASE
                WHEN SUM(avaliado_fornecedor) > 0
                THEN CAST(SUM(atendido_flt) AS DOUBLE) / SUM(avaliado_fornecedor)
                ELSE 0.0
            END AS desempenho_fornecedor,
            CASE
                WHEN SUM(avaliado_fornecedor) > 0
                THEN ROUND(100.0 * SUM(otd_flt) / SUM(avaliado_fornecedor), 2)
                ELSE 0.0
            END AS otd_pct,
            CASE
                WHEN SUM(avaliado_fornecedor) > 0
                THEN ROUND(100.0 * SUM(inq_flt) / SUM(avaliado_fornecedor), 2)
                ELSE 0.0
            END AS inq_pct,
            CASE
                WHEN SUM(avaliado_fornecedor) > 0
                THEN ROUND(100.0 * SUM(atendido_flt) / SUM(avaliado_fornecedor), 2)
                ELSE 0.0
            END AS otif_pct
        FROM fct_pedidos_indicadores
        WHERE avaliado_fornecedor > 0
        GROUP BY codigo_fornecedor, ano_mes
        ORDER BY codigo_fornecedor ASC, ano_mes ASC
        """
    )

    # 7. Resumo_Executivo (inclui desempenho global FLT e efetividade de planejamento)
    conn.execute("DROP TABLE IF EXISTS resumo_executivo")
    conn.execute(
        """
        CREATE TABLE resumo_executivo AS
        SELECT
            COUNT(*) AS pedidos_colocados_total,
            SUM(is_flt) AS pedido_FLT,
            SUM(is_slt) AS pedido_SLT,
            CASE
                WHEN COUNT(*) > 0 THEN ROUND(100.0 * SUM(is_flt) / COUNT(*), 2)
                ELSE 0.0
            END AS efetividade_planejamento_pct,
            SUM(atendido_flt) AS qtde_linhas_atendidas,
            CASE
                WHEN SUM(is_flt) > 0 THEN ROUND(100.0 * SUM(atendido_flt) / SUM(is_flt), 2)
                ELSE 0.0
            END AS desempenho_global_pct,
            CASE
                WHEN SUM(is_flt) > 0 THEN ROUND(100.0 * SUM(otd_flt) / SUM(is_flt), 2)
                ELSE 0.0
            END AS otd_pct,
            CASE
                WHEN SUM(is_flt) > 0 THEN ROUND(100.0 * SUM(inq_flt) / SUM(is_flt), 2)
                ELSE 0.0
            END AS inq_pct,
            ROUND(
                COALESCE(
                    AVG(CASE WHEN is_flt = 1 AND delay_days > 0 THEN CAST(delay_days AS DOUBLE) END),
                    0.0
                ),
                2
            ) AS atraso_medio_dias,
            MIN(ano_mes) AS min_period,
            MAX(ano_mes) AS max_period
        FROM fct_pedidos_indicadores
        """
    )

    summary_row = conn.execute(
        """
        SELECT
            pedidos_colocados_total,
            desempenho_global_pct,
            otd_pct,
            inq_pct,
            efetividade_planejamento_pct,
            min_period,
            max_period
        FROM resumo_executivo
        """
    ).fetchone()

    total_orders = int(summary_row[0]) if summary_row and summary_row[0] is not None else 0
    desempenho_global_pct = float(summary_row[1]) if summary_row and summary_row[1] is not None else 0.0
    otd_pct = float(summary_row[2]) if summary_row and summary_row[2] is not None else 0.0
    inq_pct = float(summary_row[3]) if summary_row and summary_row[3] is not None else 0.0
    efetividade_pct = float(summary_row[4]) if summary_row and summary_row[4] is not None else 0.0
    min_period = str(summary_row[5]) if summary_row and summary_row[5] else ""
    max_period = str(summary_row[6]) if summary_row and summary_row[6] else ""

    if min_period and max_period and min_period != max_period:
        period_label = f"{min_period} .. {max_period}"
    elif min_period:
        period_label = min_period
    else:
        period_label = "-"

    logger.info(
        "Indicadores calculados (%s): total=%d | Desempenho FLT=%.2f%% | OTD=%.2f%% | INQ=%.2f%% | Planejamento=%.2f%%",
        client_id or "default",
        total_orders,
        desempenho_global_pct,
        otd_pct,
        inq_pct,
        efetividade_pct,
    )

    return {
        "blocked_missing_leadtime": False,
        "missing_leadtime_pairs": [],
        "total_orders": total_orders,
        "desempenho_global_pct": desempenho_global_pct,
        "otd_pct": otd_pct,
        "inq_pct": inq_pct,
        "efetividade_planejamento_pct": efetividade_pct,
        "period_label": period_label,
    }
