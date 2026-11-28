# pme_010_importacao_limpeza.py


from __future__ import annotations

import csv
import io
import logging
import re
from datetime import date, datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import duckdb
import openpyxl

from .translation import normalize_lang, t

logger = logging.getLogger("alonissos_compraspme.importacao_limpeza")

# Layout posicional (0-indexed) para arquivo de Pedidos (6 colunas, conforme formulário do cliente):
# Coluna 0 (A): Identificação do Pedido (PO Number)
# Coluna 1 (B): Data do Pedido (Issue Date)
# Coluna 2 (C): SKU / Código do Item
# Coluna 3 (D): Código do Fornecedor
# Coluna 4 (E): Data Desejada / Prevista de Entrega (Expected Delivery Date)
# Coluna 5 (F): Quantidade Pedida / Desejada (Ordered Qty)
ORDERS_EXPECTED_COLS = 6

# Layout posicional (0-indexed) para arquivo de Entregas (5 colunas, conforme formulário do cliente):
# Coluna 0 (A): Identificação do Pedido (PO Number)
# Coluna 1 (B): SKU / Código do Item
# Coluna 2 (C): Código do Fornecedor
# Coluna 3 (D): Quantidade Entregue (Delivered Qty)
# Coluna 4 (E): Data da Entrega Real (Actual Delivery Date)
DELIVERIES_EXPECTED_COLS = 5

# Layout posicional (0-indexed) para arquivo de Leadtime (3 colunas):
# Coluna 0 (A): Código do Fornecedor
# Coluna 1 (B): SKU / Código do Item
# Coluna 2 (C): Leadtime em Dias
LEADTIME_EXPECTED_COLS = 3


def _format_cell_value(val: Any, lang: str) -> str:
    """Converte valores crus (incluindo células de data ou número do Excel/CSV) para string limpa."""
    if val is None:
        return ""
    if isinstance(val, datetime):
        dt = val.date()
        return dt.strftime("%m/%d/%Y") if normalize_lang(lang) == "en" else dt.strftime("%d/%m/%Y")
    if isinstance(val, date):
        return val.strftime("%m/%d/%Y") if normalize_lang(lang) == "en" else val.strftime("%d/%m/%Y")
    if isinstance(val, float):
        if val.is_integer():
            return str(int(val))
        return repr(val)
    return str(val).replace("\ufeff", "").strip()


def _read_csv_rows(file_path: Path, lang: str) -> List[List[str]]:
    """Lê linhas brutas de um arquivo CSV detectando encoding e delimitador."""
    raw_bytes = file_path.read_bytes()
    text: Optional[str] = None
    for enc in ("utf-8-sig", "utf-8", "cp1252", "latin-1"):
        try:
            text = raw_bytes.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    if text is None:
        text = raw_bytes.decode("utf-8", errors="replace")

    sample = text[:4096]
    delimiter = ","
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
        delimiter = dialect.delimiter
    except csv.Error:
        if sample.count(";") > sample.count(","):
            delimiter = ";"
        elif sample.count("\t") > sample.count(","):
            delimiter = "\t"

    reader = csv.reader(io.StringIO(text), delimiter=delimiter)
    return [[_format_cell_value(cell, lang) for cell in row] for row in reader]


def _read_xlsx_rows(file_path: Path, lang: str) -> List[List[str]]:
    """Lê linhas brutas da primeira planilha de um arquivo XLSX."""
    wb = openpyxl.load_workbook(filename=file_path, read_only=True, data_only=True)
    try:
        ws = wb.active
        if ws is None:
            raise ValueError(f"Arquivo XLSX sem planilha ativa: {file_path.name}")
        rows: List[List[str]] = []
        for row in ws.iter_rows(values_only=True):
            rows.append([_format_cell_value(cell, lang) for cell in row])
        return rows
    finally:
        wb.close()


def _read_tabular_positional(
    file_path: Path,
    min_columns: int,
    lang: str,
) -> Tuple[List[str], List[Tuple[int, List[str]]]]:
    """
    Lê um arquivo CSV ou XLSX exigindo que a primeira linha tenha algum cabeçalho não vazio
    em cada uma das colunas esperadas, e retorna as linhas de dados por posição (índice).
    """
    suffix = file_path.suffix.lower()
    if suffix == ".xlsx":
        raw_rows = _read_xlsx_rows(file_path, lang)
    elif suffix == ".csv":
        raw_rows = _read_csv_rows(file_path, lang)
    else:
        raise ValueError(
            f"Formato de arquivo não suportado para '{file_path.name}' ({suffix}). Use .csv ou .xlsx."
        )

    if not raw_rows:
        raise ValueError(f"Arquivo vazio: {file_path.name}")

    header_row = [str(cell or "").strip() for cell in raw_rows[0]]
    if len(header_row) < min_columns:
        raise ValueError(
            f"Arquivo '{file_path.name}' possui {len(header_row)} colunas; "
            f"mínimo esperado é {min_columns}."
        )

    # Garante que todas as colunas esperadas tenham algum nome no topo (não importa qual texto)
    for col_idx in range(min_columns):
        if header_row[col_idx] == "":
            raise ValueError(
                f"Arquivo '{file_path.name}': a coluna {col_idx + 1} não possui nome no cabeçalho."
            )

    data_rows: List[Tuple[int, List[str]]] = []
    for line_num, row in enumerate(raw_rows[1:], start=2):
        cleaned = [str(cell or "").strip() for cell in row]
        if not any(cleaned):
            continue
        if len(cleaned) < min_columns:
            cleaned.extend([""] * (min_columns - len(cleaned)))
        data_rows.append((line_num, cleaned))

    return header_row[:min_columns], data_rows


def parse_date_by_lang(raw_val: str, lang: str, column_label: str) -> Optional[date]:
    """
    Converte datas respeitando o idioma:
    - 'pt': aceita DD/MM/YYYY ou DDMMYYYY (também aceita YYYY-MM-DD se vier ISO).
    - 'en': aceita MM/DD/YYYY ou MMDDYYYY (também aceita YYYY-MM-DD se vier ISO).
    Retorna None quando o campo está vazio.
    """
    val = (raw_val or "").strip()
    if val == "":
        return None

    resolved_lang = normalize_lang(lang)

    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", val):
        try:
            return datetime.strptime(val, "%Y-%m-%d").date()
        except ValueError as exc:
            raise ValueError(t("error_invalid_date_format", resolved_lang, column=column_label)) from exc

    if resolved_lang == "en":
        patterns = [
            (r"^\d{2}/\d{2}/\d{4}$", "%m/%d/%Y"),
            (r"^\d{8}$", "%m%d%Y"),
        ]
    else:
        patterns = [
            (r"^\d{2}/\d{2}/\d{4}$", "%d/%m/%Y"),
            (r"^\d{8}$", "%d%m%Y"),
        ]

    for regex, fmt in patterns:
        if re.fullmatch(regex, val):
            try:
                return datetime.strptime(val, fmt).date()
            except ValueError as exc:
                raise ValueError(t("error_invalid_date_format", resolved_lang, column=column_label)) from exc

    raise ValueError(t("error_invalid_date_format", resolved_lang, column=column_label))


def parse_quantity_no_thousands_comma(raw_val: str, lang: str, column_label: str, allow_empty: bool = False) -> Optional[float]:
    """
    Valida e converte quantidades SEM separador de milhar por vírgula.
    Rejeita valores com vírgula de milhar (ex.: 1,000 ou 12,345.67).
    Aceita inteiros ou decimais com ponto (ex.: 150, 150.5) e, em PT, decimal com vírgula única sem milhar (ex.: 150,5).
    """
    resolved_lang = normalize_lang(lang)
    val = (raw_val or "").strip()
    if val == "":
        if allow_empty:
            return None
        raise ValueError(t("error_invalid_quantity", resolved_lang, column=column_label))

    if re.search(r"\d+,\d{3}(?:[.,]|$)", val):
        raise ValueError(t("error_invalid_quantity", resolved_lang, column=column_label))

    if val.count(",") > 1 or val.count(".") > 1:
        raise ValueError(t("error_invalid_quantity", resolved_lang, column=column_label))

    normalized_num = val
    if "," in val:
        if resolved_lang == "pt" and "." not in val:
            normalized_num = val.replace(",", ".")
        else:
            raise ValueError(t("error_invalid_quantity", resolved_lang, column=column_label))

    if not re.fullmatch(r"[+-]?\d+(?:\.\d+)?", normalized_num):
        raise ValueError(t("error_invalid_quantity", resolved_lang, column=column_label))

    num = float(normalized_num)
    if num < 0:
        raise ValueError(t("error_invalid_quantity", resolved_lang, column=column_label))

    return num


def _resolve_file_path(input_files: Dict[str, Any], keys: List[str], lang: str) -> Optional[Path]:
    """Localiza o arquivo de entrada pelo nome da chave no dicionário input_files."""
    for k in keys:
        if k in input_files and input_files[k]:
            p = Path(input_files[k])
            if p.is_file():
                return p
    return None


def import_and_clean(
    conn: duckdb.DuckDBPyConnection,
    input_files: Dict[str, Any],
    lang: str = "pt",
    client_id: str = "",
    work_dir: Optional[Path] = None,
) -> Dict[str, Any]:
    """
    Importa 3 arquivos CSV ou XLSX (Pedidos, Entregas e Leadtimes) pela POSIÇÃO fixa das colunas
    (ignorando os nomes dados pelo cliente no cabeçalho, exigindo apenas que exista algum
    texto no topo de cada coluna). Sem descrição de item e sem valores monetários.
    """
    resolved_lang = normalize_lang(lang)

    orders_path = _resolve_file_path(
        input_files,
        ["orders", "pedidos", "purchase_orders", "po", "pedidos_compra"],
        resolved_lang,
    )
    deliveries_path = _resolve_file_path(
        input_files,
        ["deliveries", "entregas", "receipts", "recebimentos"],
        resolved_lang,
    )
    leadtime_path = _resolve_file_path(
        input_files,
        ["leadtimes", "leadtime", "lead_times", "lead_time", "cadastro_leadtime"],
        resolved_lang,
    )

    if not orders_path or not deliveries_path or not leadtime_path:
        raise FileNotFoundError(t("error_missing_files", resolved_lang))

    # 1. Importação posicional de Pedidos (6 colunas: PO, Data Pedido, SKU, Fornecedor, Data Desejada, Qtd Pedida)
    _, order_rows = _read_tabular_positional(orders_path, min_columns=ORDERS_EXPECTED_COLS, lang=resolved_lang)

    cleaned_orders: List[Tuple[Any, ...]] = []
    for line_num, cols in order_rows:
        po_number = cols[0]
        raw_issue_date = cols[1]
        sku = cols[2]
        sup_code = cols[3]
        raw_expected_date = cols[4]
        raw_ordered_qty = cols[5]

        if not po_number or not sku or not sup_code:
            raise ValueError(f"Linha {line_num} de pedidos inválida: Nº Pedido, SKU ou Fornecedor ausente.")

        issue_dt = parse_date_by_lang(
            raw_issue_date,
            resolved_lang,
            t("col_data_emissao", resolved_lang),
        )
        expected_dt = parse_date_by_lang(
            raw_expected_date,
            resolved_lang,
            t("col_data_prevista", resolved_lang),
        )
        ordered_qty = parse_quantity_no_thousands_comma(
            raw_ordered_qty,
            resolved_lang,
            t("col_qtd_pedida", resolved_lang),
            allow_empty=False,
        )

        cleaned_orders.append(
            (
                line_num,
                po_number,
                issue_dt,
                sku,
                sup_code,
                expected_dt,
                ordered_qty,
            )
        )

    conn.execute("DROP TABLE IF EXISTS stg_raw_pedidos")
    conn.execute(
        """
        CREATE TABLE stg_raw_pedidos (
            order_row_num INTEGER,
            po_number VARCHAR,
            issue_date DATE,
            sku VARCHAR,
            supplier_code VARCHAR,
            expected_delivery_date DATE,
            ordered_qty DOUBLE
        )
        """
    )
    if cleaned_orders:
        conn.executemany(
            """
            INSERT INTO stg_raw_pedidos (
                order_row_num, po_number, issue_date, sku,
                supplier_code, expected_delivery_date, ordered_qty
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            cleaned_orders,
        )

    # 2. Importação posicional de Entregas (5 colunas: PO, SKU, Fornecedor, Qtd Entregue, Data Entrega)
    _, deliv_rows = _read_tabular_positional(deliveries_path, min_columns=DELIVERIES_EXPECTED_COLS, lang=resolved_lang)

    cleaned_deliveries: List[Tuple[Any, ...]] = []
    for line_num, cols in deliv_rows:
        po_number = cols[0]
        sku = cols[1]
        sup_code = cols[2]
        raw_delivered_qty = cols[3]
        raw_actual_date = cols[4]

        if not po_number or not sku or not sup_code:
            continue

        delivered_qty = parse_quantity_no_thousands_comma(
            raw_delivered_qty,
            resolved_lang,
            t("col_qtd_entregue", resolved_lang),
            allow_empty=True,
        )
        actual_dt = parse_date_by_lang(
            raw_actual_date,
            resolved_lang,
            t("col_data_entrega", resolved_lang),
        )

        cleaned_deliveries.append(
            (
                line_num,
                po_number,
                sku,
                sup_code,
                delivered_qty,
                actual_dt,
            )
        )

    conn.execute("DROP TABLE IF EXISTS stg_raw_entregas")
    conn.execute(
        """
        CREATE TABLE stg_raw_entregas (
            delivery_row_num INTEGER,
            po_number VARCHAR,
            sku VARCHAR,
            supplier_code VARCHAR,
            delivered_qty DOUBLE,
            actual_delivery_date DATE
        )
        """
    )
    if cleaned_deliveries:
        conn.executemany(
            """
            INSERT INTO stg_raw_entregas (
                delivery_row_num, po_number, sku, supplier_code,
                delivered_qty, actual_delivery_date
            ) VALUES (?, ?, ?, ?, ?, ?)
            """,
            cleaned_deliveries,
        )

    # 3. Consolida Pedidos + Entregas em stg_pedidos para o cálculo de indicadores
    conn.execute("DROP TABLE IF EXISTS stg_pedidos")
    conn.execute(
        """
        CREATE TABLE stg_pedidos AS
        WITH deliv_agg AS (
            SELECT
                TRIM(po_number) AS po_number,
                TRIM(sku) AS sku,
                TRIM(supplier_code) AS supplier_code,
                SUM(COALESCE(delivered_qty, 0.0)) AS delivered_qty,
                MAX(actual_delivery_date) AS actual_delivery_date
            FROM stg_raw_entregas
            GROUP BY TRIM(po_number), TRIM(sku), TRIM(supplier_code)
        )
        SELECT
            p.order_row_num AS row_num,
            TRIM(p.supplier_code) AS supplier_key,
            TRIM(p.supplier_code) AS supplier_code,
            TRIM(p.supplier_code) AS supplier_name,
            TRIM(p.sku) AS sku,
            TRIM(p.po_number) AS po_number,
            p.issue_date,
            p.expected_delivery_date,
            d.actual_delivery_date,
            COALESCE(p.ordered_qty, 0.0) AS ordered_qty,
            COALESCE(d.delivered_qty, 0.0) AS delivered_qty
        FROM stg_raw_pedidos p
        LEFT JOIN deliv_agg d
            ON TRIM(p.po_number) = d.po_number
           AND TRIM(p.sku) = d.sku
           AND TRIM(p.supplier_code) = d.supplier_code
        ORDER BY p.order_row_num ASC
        """
    )

    # 4. Importação posicional de Leadtimes (3 colunas: Fornecedor, SKU, Leadtime em dias)
    _, lt_rows = _read_tabular_positional(leadtime_path, min_columns=LEADTIME_EXPECTED_COLS, lang=resolved_lang)

    cleaned_leadtimes: List[Tuple[Any, ...]] = []
    for line_num, cols in lt_rows:
        supplier_key = cols[0]
        sku = cols[1]
        lt_raw = cols[2]

        if not supplier_key or not sku or lt_raw == "":
            continue

        lt_val = parse_quantity_no_thousands_comma(
            lt_raw,
            resolved_lang,
            t("col_leadtime_dias", resolved_lang),
            allow_empty=False,
        )
        if lt_val is None or lt_val <= 0:
            continue

        cleaned_leadtimes.append((supplier_key, sku, int(round(lt_val))))

    conn.execute("DROP TABLE IF EXISTS stg_leadtimes")
    conn.execute(
        """
        CREATE TABLE stg_leadtimes (
            supplier_key VARCHAR,
            sku VARCHAR,
            leadtime_days INTEGER
        )
        """
    )
    if cleaned_leadtimes:
        conn.executemany(
            """
            INSERT INTO stg_leadtimes (supplier_key, sku, leadtime_days)
            VALUES (?, ?, ?)
            """,
            cleaned_leadtimes,
        )

    orders_final_count = conn.execute("SELECT COUNT(*) FROM stg_pedidos").fetchone()[0]

    logger.info(
        "Importação de 3 arquivos (%s, %s, %s) concluída (%s): %d pedidos, %d entregas e %d leadtimes carregados.",
        orders_path.suffix.lower(),
        deliveries_path.suffix.lower(),
        leadtime_path.suffix.lower(),
        client_id or "default",
        orders_final_count,
        len(cleaned_deliveries),
        len(cleaned_leadtimes),
    )

    return {
        "orders_count": int(orders_final_count),
        "deliveries_count": len(cleaned_deliveries),
        "leadtimes_count": len(cleaned_leadtimes),
    }
