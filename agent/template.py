"""读懂“你要填的那张表”。

用户准备好的 Excel 通常长这样（年份为列）：

        A            B          C          D
  1   指标          2019年     2020年     2021年
  2   地区生产总值
  3   第一产业
  ...

也可能反过来（年份为行）。这里负责自动认出表头位置、年份列、指标列，
后面填充阶段才知道该往哪个格子写。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from .normalize import parse_year, split_unit, norm_text

MAX_SCAN_ROWS = 200
MAX_SCAN_COLS = 80
JUNK_PREFIXES = ("注", "说明", "资料来源", "数据来源", "来源", "备注")


@dataclass
class TemplateLayout:
    sheet: str
    orientation: str                 # "years_cols" | "years_rows"
    header_row: int                  # 1-based，年份所在行
    year_cols: dict[int, int]        # 列号 → 年份
    indicator_col: int               # 指标所在列（1-based）
    indicator_rows: dict[int, str]   # 行号 → 指标名
    header_units: dict[int, str | None] = field(default_factory=dict)
    year_col: int | None = None      # years_rows 版式时：年份所在列
    year_rows: dict[int, int] = field(default_factory=dict)  # 行号 → 年份（years_rows 版式）

    @property
    def years(self) -> list[int]:
        if self.orientation == "years_cols":
            return sorted(self.year_cols.values())
        return sorted(self.year_rows.values())

    def describe(self) -> str:
        ys = self.years
        span = f"{ys[0]}–{ys[-1]}" if ys else "无"
        if self.orientation == "years_cols":
            return (f"工作表「{self.sheet}」：指标在 {self.indicator_col} 列（{len(self.indicator_rows)} 行），"
                    f"年份在 {self.header_row} 行（{len(ys)} 个年份 {span}）")
        return (f"工作表「{self.sheet}」：指标在 {self.header_row} 行（{len(self.indicator_rows)} 列），"
                f"年份在 {self.year_col} 列（{len(ys)} 个年份 {span}）")


def _cell_text(v) -> str:
    if v is None:
        return ""
    if isinstance(v, float) and v == int(v):
        return str(int(v))
    return str(v).strip()


def _load_grid(path: str | Path, sheet: str | None = None):
    from openpyxl import load_workbook

    keep_vba = Path(path).suffix.lower() == ".xlsm"
    wb = load_workbook(path, keep_vba=keep_vba)
    sheets = [sheet] if sheet else [ws.title for ws in wb.worksheets]
    grids = {}
    for name in sheets:
        ws = wb[name]
        grid = {}
        for r in range(1, min(ws.max_row, MAX_SCAN_ROWS) + 1):
            for c in range(1, min(ws.max_column, MAX_SCAN_COLS) + 1):
                grid[(r, c)] = _cell_text(ws.cell(row=r, column=c).value)
        grids[name] = grid
    return wb, grids


def detect_layout(wb, sheet: str) -> TemplateLayout | None:
    ws = wb[sheet]
    nrow = min(ws.max_row, MAX_SCAN_ROWS)
    ncol = min(ws.max_column, MAX_SCAN_COLS)
    grid = {(r, c): _cell_text(ws.cell(row=r, column=c).value) for r in range(1, nrow + 1) for c in range(1, ncol + 1)}

    # ---- 候选 1：年份在行（表头行里有 >=2 个年份）----
    best_row, best_years = None, {}
    for r in range(1, nrow + 1):
        ymap = {}
        for c in range(1, ncol + 1):
            y = parse_year(grid.get((r, c), ""))
            if y:
                ymap[c] = y
        if len(ymap) > len(best_years):
            best_row, best_years = r, ymap
    layout_cols = None
    if best_row and len(best_years) >= 2:
        first_year_col = min(best_years)
        ind_col = _pick_indicator_col(grid, best_row, first_year_col, nrow)
        if ind_col:
            ind_rows = _collect_indicator_rows(grid, best_row, ind_col, first_year_col, nrow)
            layout_cols = TemplateLayout(
                sheet=sheet, orientation="years_cols", header_row=best_row,
                year_cols=best_years, indicator_col=ind_col, indicator_rows=ind_rows,
                header_units={c: split_unit(grid.get((best_row, c), ""))[1] for c in best_years},
            )

    # ---- 候选 2：年份在列（某列里有 >=2 个年份）----
    best_col, best_rows = None, {}
    for c in range(1, ncol + 1):
        ymap = {}
        for r in range(1, nrow + 1):
            y = parse_year(grid.get((r, c), ""))
            if y:
                ymap[r] = y
        if len(ymap) > len(best_rows):
            best_col, best_rows = c, ymap
    layout_rows = None
    if best_col and len(best_rows) >= 2:
        header_row = _pick_header_row(grid, best_col, nrow, ncol)
        if header_row:
            ind_cols = {}
            for c in range(1, ncol + 1):
                if c == best_col:
                    continue
                label = grid.get((header_row, c), "")
                if label and parse_year(label) is None:
                    ind_cols[c] = label
            if len(ind_cols) >= 1:
                layout_rows = TemplateLayout(
                    sheet=sheet, orientation="years_rows", header_row=header_row,
                    year_cols={}, indicator_col=0, indicator_rows=ind_cols,
                    year_col=best_col, year_rows=best_rows,
                    header_units={c: split_unit(v)[1] for c, v in ind_cols.items()},
                )

    # 默认偏向“年份为列”（更常见的报送格式）；只有它不成立才用转置版式
    return layout_cols or layout_rows


def _pick_indicator_col(grid, header_row: int, first_year_col: int, nrow: int) -> int | None:
    """在年份列左侧挑一列，作为指标名所在列：取非空文字最多的那列。"""
    best, best_score = None, 0
    for c in range(1, first_year_col):
        score = 0
        for r in range(header_row + 1, nrow + 1):
            t = grid.get((r, c), "")
            if t and parse_year(t) is None:
                score += 1
        if score > best_score:
            best, best_score = c, score
    return best


def _pick_header_row(grid, year_col: int, nrow: int, ncol: int) -> int | None:
    """年份为列版式：年份列上方，文字最多的一行就是表头行。"""
    first_year_row = min(r for r in range(1, nrow + 1) if parse_year(grid.get((r, year_col), "")))
    best, best_score = None, 0
    for r in range(1, first_year_row + 1):
        score = sum(1 for c in range(1, ncol + 1)
                    if c != year_col and grid.get((r, c), "") and parse_year(grid.get((r, c), "")) is None)
        if score > best_score:
            best, best_score = r, score
    return best


def _collect_indicator_rows(grid, header_row: int, ind_col: int, first_year_col: int,
                            nrow: int) -> dict[int, str]:
    out: dict[int, str] = {}
    last_label = ""
    for r in range(header_row + 1, nrow + 1):
        parts = []
        for c in range(1, first_year_col):
            t = grid.get((r, c), "")
            if t and parse_year(t) is None:
                parts.append(t)
        label = " ".join(parts).strip()
        if not label:
            row_has_data = any(grid.get((r, c), "") for c in range(1, 81))
            if row_has_data and last_label:
                label = last_label
            else:
                continue
        if label.startswith(JUNK_PREFIXES) or not norm_text(label):
            continue
        out[r] = label
        last_label = label
    return out


def choose_sheet(path: str | Path, sheet: str | None = None) -> tuple[object, TemplateLayout]:
    """打开模板并选出可用的工作表（优先用户指定，其次第一个能识别的）。"""
    wb, _grids = _load_grid(path, sheet)
    candidates = [sheet] if sheet else [ws.title for ws in wb.worksheets]
    for name in candidates:
        if name not in wb.sheetnames:
            raise ValueError(f"工作簿里没有工作表「{name}」，现有：{wb.sheetnames}")
        layout = detect_layout(wb, name)
        if layout and (layout.year_cols or layout.indicator_col) and layout.indicator_rows:
            return wb, layout
    raise ValueError(
        "认不出模板结构。请在目标表里保留一行年份（如 2019、2020…）"
        "和一列指标名；或用 --years / --indicators 手动指定。"
    )
