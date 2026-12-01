"""没有现成模板时，直接生成一张汇总表（“把这几条数据整合成一个 Excel”）。"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from .records import RecordStore
from .template import TemplateLayout

THIN = Side(style="thin", color="BFBFBF")
BORDER = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)
HEAD_FILL = PatternFill("solid", fgColor="F2F2F2")


@dataclass
class BuildSpec:
    title: str
    indicators: list[str]
    years: list[int]
    sources: list[str]


def resolve_indicators(store: RecordStore, wanted: list[str] | None, min_score: float = 80.0) -> list[str]:
    """把用户写的指标名对齐到记录库里真实存在的名字（保留用户写法更好看）。"""
    if not wanted:
        # 没指定：取覆盖年份最多的前 40 个指标
        scored = []
        for key in {r.key for r in store.records}:
            years = {r.year for r in store.records if r.key == key}
            scored.append((len(years), key))
        scored.sort(reverse=True)
        names = []
        for _n, key in scored[:40]:
            sample = next(r.indicator for r in store.records if r.key == key)
            names.append(sample)
        return names

    out: list[str] = []
    for w in wanted:
        name = w.strip()
        if not name:
            continue
        cands = store.candidates(name, min_score=min_score)
        out.append(cands[0][1] if cands else name)
    return out


def build_workbook(store: RecordStore, spec: BuildSpec) -> tuple[Workbook, TemplateLayout]:
    wb = Workbook()
    ws = wb.active
    ws.title = "汇总"

    ws["A1"] = spec.title
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=1 + len(spec.years))
    ws["A1"].font = Font(bold=True, size=14)
    ws["A1"].alignment = Alignment(horizontal="center")

    ws.cell(row=2, column=1, value="指标")
    for i, y in enumerate(spec.years):
        ws.cell(row=2, column=2 + i, value=y)
    for c in range(1, 2 + len(spec.years)):
        cell = ws.cell(row=2, column=c)
        cell.font = Font(bold=True)
        cell.alignment = Alignment(horizontal="center")
        cell.fill = HEAD_FILL
        cell.border = BORDER

    indicator_rows: dict[int, str] = {}
    header_units = {}
    for i, name in enumerate(spec.indicators):
        r = 3 + i
        ws.cell(row=r, column=1, value=name).border = BORDER
        indicator_rows[r] = name
        for j in range(len(spec.years)):
            cell = ws.cell(row=r, column=2 + j)
            cell.border = BORDER
            cell.number_format = "#,##0.00"

    ws.column_dimensions["A"].width = 34
    for j in range(len(spec.years)):
        ws.column_dimensions[get_column_letter(2 + j)].width = 13
    ws.freeze_panes = "B3"

    layout = TemplateLayout(
        sheet="汇总",
        orientation="years_cols",
        header_row=2,
        year_cols={2 + i: y for i, y in enumerate(spec.years)},
        indicator_col=1,
        indicator_rows=indicator_rows,
        header_units=header_units,
    )
    return wb, layout


def years_from_store(store: RecordStore, span: tuple[int, int] | None) -> list[int]:
    ys = sorted({r.year for r in store.records})
    if not ys:
        return []
    if span:
        lo, hi = span
        return [y for y in ys if lo <= y <= hi] or list(range(lo, hi + 1))
    return ys
