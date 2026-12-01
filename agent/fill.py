"""把记录库填进目标模板。默认只写“认得准”的格子，其余留给报告。"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from openpyxl.styles import PatternFill

from .normalize import convert_value, split_unit
from .records import Record, RecordStore
from .template import TemplateLayout

MARK_FILL = PatternFill("solid", fgColor="FFF2CC")     # 低置信度
MISSING_FILL = PatternFill("solid", fgColor="FCE4E4")  # 没找到
CONFLICT_FILL = PatternFill("solid", fgColor="FFE8CC")  # 多来源数值冲突


@dataclass
class FillItem:
    sheet: str
    cell: str
    row: int
    col: int
    indicator: str
    year: int
    status: str            # filled / kept / missing / low_confidence / converted / skipped
    value: float | None = None
    score: float = 0.0
    matched: str = ""
    unit_src: str | None = None
    unit_dst: str | None = None
    note: str = ""
    key: str = ""

    def as_row(self) -> dict:
        return {
            "工作表": self.sheet, "单元格": self.cell, "指标": self.indicator, "年份": self.year,
            "状态": self.status, "值": self.value, "匹配度": round(self.score, 1),
            "命中指标": self.matched, "源单位": self.unit_src or "", "目标单位": self.unit_dst or "",
            "说明": self.note,
        }


@dataclass
class FillResult:
    items: list[FillItem] = field(default_factory=list)
    layout: TemplateLayout | None = None

    def count(self, status: str) -> int:
        return sum(1 for i in self.items if i.status == status)

    @property
    def filled(self) -> int:
        """干净写入的格子数；来源冲突的格单独计数，不重复算。"""
        return sum(1 for i in self.items if i.status in ("filled", "converted"))

    @property
    def conflicts(self) -> int:
        return self.count("conflict")

    def summary(self) -> str:
        s = (f"已填 {self.filled} 格 | 原有数据保留 {self.count('kept')} | "
             f"待人工确认 {self.count('low_confidence')} | 未找到 {self.count('missing')}")
        if self.conflicts:
            s += f" | 来源冲突 {self.conflicts}"
        return s


def _unit_of(label: str) -> tuple[str, str | None]:
    name, unit = split_unit(label)
    return (name or label), unit


def fill_template(wb, layout: TemplateLayout, store: RecordStore, *,
                  min_score: float = 85.0, overwrite: bool = False,
                  apply_low: bool = False, mark: bool = False,
                  convert_units: bool = True, allowed_keys: set[str] | None = None,
                  conflict_policy: str = "latest",
                  log=lambda m: None) -> FillResult:
    ws = wb[layout.sheet]
    result = FillResult(layout=layout)

    if layout.orientation == "years_cols":
        tasks = []
        for row, label in layout.indicator_rows.items():
            name, unit = _unit_of(label)
            for col, year in layout.year_cols.items():
                tasks.append((row, col, year, name, unit))
    else:
        tasks = []
        for col, label in layout.indicator_rows.items():   # 此处 col 实为指标列
            name, unit = _unit_of(label)
            for row, year in layout.year_rows.items():
                tasks.append((row, col, year, name, unit))

    # 每行的“是否被勾选”只跟指标名有关，缓存一次即可
    allowed_cache: dict[str, bool] = {}

    def row_allowed(name: str) -> bool:
        if allowed_keys is None:
            return True
        if name not in allowed_cache:
            cands = store.candidates(name, min_score=70.0)
            # 压根匹配不上任何指标的占位行，照常走后面的“未找到”流程
            allowed_cache[name] = (not cands) or cands[0][1] in allowed_keys
        return allowed_cache[name]

    for row, col, year, name, unit in tasks:
        cell = ws.cell(row=row, column=col)
        coord = cell.coordinate
        if not row_allowed(name):
            # 用户没勾选这条指标 → 整行标灰，不读也不写
            result.items.append(FillItem(layout.sheet, coord, row, col, name, year,
                                         "skipped", note="未勾选该指标"))
            continue
        existing = cell.value
        if existing not in (None, "") and not overwrite:
            kept = existing if isinstance(existing, (int, float)) else None
            result.items.append(FillItem(layout.sheet, coord, row, col, name, year,
                                         "kept", value=kept, note=f"模板已有值：{existing}"))
            continue

        m = store.resolve(name, year, min_score=min_score, policy=conflict_policy)
        rec, score, matched = m.record, m.score, m.matched_name
        if rec is None:
            low_m = store.resolve(name, year, min_score=max(60.0, min_score - 25))
            low = low_m.record
            if low is not None and apply_low:
                rec, score, matched = low, low_m.score, low_m.matched_name
            else:
                note = ""
                if low is not None:
                    note = f"最接近的候选：「{low_m.matched_name}」{low.raw}（匹配度 {low_m.score:.0f}，低于阈值）"
                result.items.append(FillItem(layout.sheet, coord, row, col, name, year,
                                             "missing", note=note,
                                             score=low_m.score if low else 0.0,
                                             matched=low_m.matched_name if low else ""))
                if mark:
                    cell.fill = MISSING_FILL
                continue
        elif m.conflict and conflict_policy == "skip":
            result.items.append(FillItem(layout.sheet, coord, row, col, name, year,
                                         "conflict", value=None, score=score, matched=matched,
                                         unit_src=rec.unit, unit_dst=unit,
                                         note=m.conflict_note(), key=rec.key))
            if mark:
                cell.fill = CONFLICT_FILL
            continue

        value, converted = (rec.value, False)
        if convert_units:
            value, converted = convert_value(rec.value, rec.unit, unit)

        cell.value = value
        if m.conflict:
            status = "conflict"
        else:
            status = "converted" if converted else "filled"
        notes = []
        if m.conflict:
            notes.append(m.conflict_note())
        if converted:
            notes.append(f"{rec.unit} → {unit}" + (f"（×{rec.value / value:.4g}）" if value else ""))
        if rec.source and not m.conflict:
            notes.append(f"来源 {rec.source}" + (f" p{rec.page}" if rec.page else ""))
        result.items.append(FillItem(layout.sheet, coord, row, col, name, year, status,
                                     value=value, score=score, matched=matched,
                                     unit_src=rec.unit, unit_dst=unit,
                                     note="；".join(notes),
                                     key=rec.key))
        if mark and m.conflict:
            cell.fill = CONFLICT_FILL
        elif mark and score < min_score + 5:
            cell.fill = MARK_FILL
    return result


def apply_year_range(layout: TemplateLayout, years: tuple[int, int] | None) -> None:
    """按 --years 收窄要填的年份范围（模板里多出来的年份不填）。"""
    if not years:
        return
    lo, hi = years
    if layout.orientation == "years_cols":
        layout.year_cols = {c: y for c, y in layout.year_cols.items() if lo <= y <= hi}
    else:
        layout.year_rows = {r: y for r, y in layout.year_rows.items() if lo <= y <= hi}
