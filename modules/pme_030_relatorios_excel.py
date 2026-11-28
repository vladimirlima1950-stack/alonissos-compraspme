# pme_030_relatorios_excel.py

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, List, Optional, Sequence

import math

import duckdb
import openpyxl
from openpyxl.chart import LineChart, Reference
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from .translation import normalize_lang, t

logger = logging.getLogger("alonissos_compraspme.relatorios_excel")

# Paleta sobria (slate / navy profissional)
HEADER_FILL = PatternFill(start_color="1F3A52", end_color="1F3A52", fill_type="solid")
HEADER_FONT = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
ZEBRA_FILL = PatternFill(start_color="F4F7FA", end_color="F4F7FA", fill_type="solid")
DATA_FONT = Font(name="Calibri", size=10, color="1E293B")
THIN_SIDE = Side(border_style="thin", color="D1D5DB")
CELL_BORDER = Border(left=THIN_SIDE, right=THIN_SIDE, top=THIN_SIDE, bottom=THIN_SIDE)


def _style_worksheet_table(
    ws: openpyxl.worksheet.worksheet.Worksheet,
    headers: Sequence[str],
    rows: Sequence[Sequence[Any]],
    int_cols: Sequence[int] = (),
    pct_cols: Sequence[int] = (),
    dec_cols: Sequence[int] = (),
) -> None:
    """Escreve cabeçalho, dados e aplica formatação tabular padronizada no openpyxl."""
    ws.append(list(headers))
    ws.freeze_panes = "A2"
    ws.views.sheetView[0].showGridLines = True

    for col_idx in range(1, len(headers) + 1):
        cell = ws.cell(row=1, column=col_idx)
        cell.fill = HEADER_FILL
        cell.font = HEADER_FONT
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = CELL_BORDER
    ws.row_dimensions[1].height = 26

    for r_offset, row_values in enumerate(rows, start=2):
        ws.append(list(row_values))
        is_even = (r_offset % 2 == 0)
        for c_idx in range(1, len(headers) + 1):
            cell = ws.cell(row=r_offset, column=c_idx)
            cell.font = DATA_FONT
            cell.border = CELL_BORDER
            if is_even:
                cell.fill = ZEBRA_FILL

            if c_idx in int_cols:
                cell.number_format = "#,##0"
                cell.alignment = Alignment(horizontal="right", vertical="center")
            elif c_idx in pct_cols:
                cell.number_format = "0.00%"
                cell.alignment = Alignment(horizontal="right", vertical="center")
            elif c_idx in dec_cols:
                cell.number_format = "#,##0.00"
                cell.alignment = Alignment(horizontal="right", vertical="center")
            else:
                cell.alignment = Alignment(horizontal="left", vertical="center")

    if rows:
        ws.auto_filter.ref = f"A1:{get_column_letter(len(headers))}{len(rows) + 1}"

    # Ajuste automático de largura das colunas
    for c_idx, header_text in enumerate(headers, start=1):
        max_len = len(str(header_text or ""))
        for r_idx in range(2, len(rows) + 2):
            val = ws.cell(row=r_idx, column=c_idx).value
            if val is not None:
                val_len = len(f"{val:.2%}") if c_idx in pct_cols and isinstance(val, (int, float)) else len(str(val))
                if val_len > max_len:
                    max_len = val_len
        ws.column_dimensions[get_column_letter(c_idx)].width = min(max(max_len + 4, 14), 38)


def generate_excel_report(
    conn: duckdb.DuckDBPyConnection,
    output_path: str | Path,
    lang: str = "pt",
    client_id: str = "",
) -> Path:
    """
    Gera o arquivo supplier_performance.xlsx a partir das tabelas calculadas no DuckDB:
    - Aba 1: Desempenho_Global_Forn (PT) / Global_Supplier_Performance (EN)
    - Aba 2: Desempenho_Mes_Forn (PT) / Monthly_Supplier_Performance (EN)
    - Aba 3: Planejamento_Mes (PT) / Monthly_Planning (EN)
    - Aba 4: Planejamento_Global (PT) / Global_Planning (EN)
    - Aba 5: Evolucao_Global (PT) / Global_Trend (EN) + Gráfico de desempenho global ao longo do período
    """
    resolved_lang = normalize_lang(lang)
    out_file = Path(output_path)
    out_file.parent.mkdir(parents=True, exist_ok=True)

    wb = openpyxl.Workbook()
    # Remove planilha padrão vazia depois de criar a primeira aba
    default_ws = wb.active

    # 1. Aba Desempenho_Global_Forn (mantendo os nomes exatos das abas/colunas em PT e traduzindo em EN)
    ws_glob_forn = wb.create_sheet(title=t("sheet_desempenho_global_forn", resolved_lang))
    glob_forn_rows = conn.execute(
        """
        SELECT
            codigo_fornecedor,
            qtde_linhas_pedidas,
            qtde_linhas_atendidas,
            desempenho_fornecedor,
            atraso_medio_dias
        FROM desempenho_global_forn
        ORDER BY codigo_fornecedor ASC
        """
    ).fetchall()

    _style_worksheet_table(
        ws=ws_glob_forn,
        headers=[
            t("col_fornecedor_codigo", resolved_lang),
            t("col_qtde_linhas_pedidas", resolved_lang),
            t("col_qtde_linhas_atendidas", resolved_lang),
            t("col_desempenho_fornecedor", resolved_lang),
            t("col_atraso_medio_dias", resolved_lang),
        ],
        rows=glob_forn_rows,
        int_cols=(2, 3),
        pct_cols=(4,),
        dec_cols=(5,),
    )

    # 2. Aba Desempenho_Mes_Forn
    ws_mes_forn = wb.create_sheet(title=t("sheet_desempenho_mes_forn", resolved_lang))
    mes_forn_rows = conn.execute(
        """
        SELECT
            codigo_fornecedor,
            ano_mes,
            qtde_linhas_pedidas,
            qtde_linhas_atendidas,
            desempenho_fornecedor
        FROM desempenho_mes_forn
        ORDER BY codigo_fornecedor ASC, ano_mes ASC
        """
    ).fetchall()

    _style_worksheet_table(
        ws=ws_mes_forn,
        headers=[
            t("col_fornecedor_codigo", resolved_lang),
            t("col_ano_mes", resolved_lang),
            t("col_qtde_linhas_pedidas", resolved_lang),
            t("col_qtde_linhas_atendidas", resolved_lang),
            t("col_desempenho_fornecedor", resolved_lang),
        ],
        rows=mes_forn_rows,
        int_cols=(3, 4),
        pct_cols=(5,),
    )

    # 3. Aba Planejamento_Mes
    ws_plan_mes = wb.create_sheet(title=t("sheet_planejamento_mes", resolved_lang))
    plan_mes_rows = conn.execute(
        """
        SELECT
            codigo_fornecedor,
            pedido_FLT,
            pedido_SLT,
            ano_mes,
            pedidos_colocados_total,
            efetividade_planejamento
        FROM planejamento_mes
        ORDER BY codigo_fornecedor ASC, ano_mes ASC
        """
    ).fetchall()

    _style_worksheet_table(
        ws=ws_plan_mes,
        headers=[
            t("col_fornecedor_codigo", resolved_lang),
            t("col_pedido_flt", resolved_lang),
            t("col_pedido_slt", resolved_lang),
            t("col_ano_mes", resolved_lang),
            t("col_pedidos_colocados_total", resolved_lang),
            t("col_efetividade_planejamento", resolved_lang),
        ],
        rows=plan_mes_rows,
        int_cols=(2, 3, 5),
        pct_cols=(6,),
    )

    # 4. Aba Planejamento_Global
    ws_plan_glob = wb.create_sheet(title=t("sheet_planejamento_global", resolved_lang))
    plan_glob_rows = conn.execute(
        """
        SELECT
            codigo_fornecedor,
            pedido_FLT,
            pedido_SLT,
            pedidos_colocados_total,
            efetividade_planejamento
        FROM planejamento_global
        ORDER BY codigo_fornecedor ASC
        """
    ).fetchall()

    _style_worksheet_table(
        ws=ws_plan_glob,
        headers=[
            t("col_fornecedor_codigo", resolved_lang),
            t("col_pedido_flt", resolved_lang),
            t("col_pedido_slt", resolved_lang),
            t("col_pedidos_colocados_total", resolved_lang),
            t("col_efetividade_planejamento", resolved_lang),
        ],
        rows=plan_glob_rows,
        int_cols=(2, 3, 4),
        pct_cols=(5,),
    )

    # 5. Aba Evolucao_Global + Gráfico de desempenho global ao longo do período
    ws_trend = wb.create_sheet(title=t("sheet_evolucao_global", resolved_lang))
    trend_rows = conn.execute(
        """
        SELECT
            ano_mes,
            SUM(qtde_linhas_pedidas) AS qtde_linhas_pedidas,
            SUM(qtde_linhas_atendidas) AS qtde_linhas_atendidas,
            CASE
                WHEN SUM(qtde_linhas_pedidas) > 0
                THEN CAST(SUM(qtde_linhas_atendidas) AS DOUBLE) / SUM(qtde_linhas_pedidas)
                ELSE 0.0
            END AS desempenho_global
        FROM desempenho_mes_forn
        GROUP BY ano_mes
        ORDER BY ano_mes ASC
        """
    ).fetchall()
    
    # Ajusta dinamicamente o limite inferior do eixo Y
    min_perf = min(row[3] for row in trend_rows)
    axis_min = max(
        0.0,
        round((min_perf - 0.05) / 0.05) * 0.05
    )
        
    

    _style_worksheet_table(
        ws=ws_trend,
        headers=[
            t("col_ano_mes", resolved_lang),
            t("col_qtde_linhas_pedidas", resolved_lang),
            t("col_qtde_linhas_atendidas", resolved_lang),
            t("col_desempenho_global", resolved_lang),
        ],
        rows=trend_rows,
        int_cols=(2, 3),
        pct_cols=(4,),
    )

    # Insere gráfico de linha do desempenho global ao longo do período
    if len(trend_rows) >= 1:
        chart = LineChart()
        chart.y_axis.delete = False
        chart.x_axis.delete = False
        chart.title = t("chart_global_title", resolved_lang)
        # chart.style = 10
        chart.y_axis.title = t("chart_global_y_axis", resolved_lang)
        # chart.x_axis.title = t("chart_global_x_axis", resolved_lang)
        
        chart.y_axis.scaling.min = axis_min
        chart.y_axis.scaling.max = 1.0
        chart.y_axis.majorUnit = 0.10
        chart.y_axis.number_format = "0%"
        chart.legend = None
        chart.width = 30
        chart.height = 12

        data_ref = Reference(ws_trend, min_col=4, min_row=1, max_row=len(trend_rows) + 1)
        cats_ref = Reference(ws_trend, min_col=1, min_row=2, max_row=len(trend_rows) + 1)
        chart.add_data(data_ref, titles_from_data=True)
        chart.set_categories(cats_ref)

        if chart.series:
            series = chart.series[0]
            series.graphicalProperties.line.solidFill = "1F3A52"
            series.graphicalProperties.line.width = 28000
            series.marker.symbol = "circle"
            series.marker.size = 10
            series.marker.graphicalProperties.solidFill = "1F3A52"
            series.marker.graphicalProperties.line.solidFill = "1F3A52"

        ws_trend.add_chart(chart, "F2")

    if default_ws is not None and default_ws.title in wb.sheetnames:
        wb.remove(default_ws)

    wb.save(out_file)
    logger.info(
        "Relatório Excel gerado com sucesso (%s): %s",
        client_id or "default",
        out_file,
    )
    return out_file
