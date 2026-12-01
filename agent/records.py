"""记录库：抽取阶段的产物，也是“智能体对数据的理解”。

每条记录 = 一个 (指标, 年份) 的观测值。中间产物落盘成 CSV，人可以逐条核对，
这一步是整套流程可信度的来源：先看清楚它读到了什么，再让它写进你的表。

多本年鉴一起喂进来时，同一 (指标, 年份) 可能有多条互相矛盾的值——年鉴会修订历史
数据。这里不偷偷取第一条，而是把候选全留着，按策略挑一个并把冲突标出来。
"""
from __future__ import annotations

import csv
import re
from dataclasses import dataclass, field, asdict
from pathlib import Path

from rapidfuzz import fuzz

from .normalize import UNIT_FACTORS, canonical_unit, norm_indicator, norm_text


NUMERAL_RE = re.compile(r"[一二三四五六七八九十百零〇0-9]+")


def _numerals(text: str) -> str:
    return "|".join(NUMERAL_RE.findall(text))


@dataclass
class Record:
    indicator: str          # 指标名（已归一化前的原始名）
    year: int
    value: float | None
    unit: str | None = None
    source: str = ""        # 文件名
    page: int | None = None # PDF 页码（从 1 开始）
    table: str = ""         # 表名/表号
    raw: str = ""           # 原始单元格文本，便于人工核对
    layout: str = ""        # 版式：rows=年份为行 / cols=年份为列
    seq: int = 0            # 入库顺序（越小越先读进来）

    @property
    def key(self) -> str:
        return norm_indicator(self.indicator)

    def to_row(self) -> dict:
        d = asdict(self)
        return d

    def label(self) -> str:
        return f"{self.source}" + (f" p{self.page}" if self.page else "")


FIELDS = ["indicator", "year", "value", "unit", "source", "page", "table", "layout", "raw"]


@dataclass
class Match:
    """一次 (指标, 年份) 查询的结果。"""
    record: Record | None = None
    score: float = 0.0
    matched_name: str = ""
    alternatives: list[Record] = field(default_factory=list)
    conflict: bool = False       # 多个来源给出不同数值

    @property
    def value(self) -> float | None:
        return self.record.value if self.record else None

    def conflict_note(self) -> str:
        if not self.conflict or not self.record:
            return ""
        parts = [f"{self.record.label()}：{_fmt(self.record.value)}{self.record.unit or ''}"]
        for r in self.alternatives:
            parts.append(f"{r.label()}：{_fmt(r.value)}{r.unit or ''}")
        return "来源冲突｜" + "；".join(parts)


def _fmt(v) -> str:
    if v is None:
        return "—"
    if abs(v - round(v)) < 1e-9:
        return f"{v:,.0f}"
    return f"{v:,.4f}".rstrip("0").rstrip(".")


def _base_value(rec: Record) -> tuple[float, str]:
    """把数值换成同族基准单位，便于跨单位比较。"""
    u = canonical_unit(rec.unit)
    fam = UNIT_FACTORS.get(u) if u else None
    if not fam or rec.value is None:
        return (rec.value or 0.0), (u or "")
    return rec.value * fam[1], fam[0]


def _same_value(a: Record, b: Record, tol: float = 1e-6) -> bool:
    va, fa = _base_value(a)
    vb, fb = _base_value(b)
    if fa != fb:
        return False
    denom = max(abs(va), abs(vb), 1.0)
    return abs(va - vb) / denom <= tol


class RecordStore:
    def __init__(self) -> None:
        self.records: list[Record] = []
        self.blocks: list[dict] = []      # 原样保留的表格（行=类别，列=指标），用于“还原表格”导出
        self._by_key: dict[str, list[Record]] = {}
        self._seq = 0
        self._src_year: dict[str, int] = {}
        self._cand_cache: dict[tuple[str, float], list[tuple[float, str]]] = {}

    def add_block(self, block: dict) -> None:
        if block and block.get("rows"):
            self.blocks.append(block)

    def add(self, rec: Record) -> None:
        if rec.value is None:
            return
        self._seq += 1
        if not rec.seq:
            rec.seq = self._seq
        self.records.append(rec)
        self._by_key.setdefault(rec.key, []).append(rec)
        src = rec.source or ""
        self._src_year[src] = max(self._src_year.get(src, 0), rec.year)
        self._cand_cache.clear()

    def source_years(self) -> dict[str, int]:
        """每个来源文件覆盖到的最新年份 —— 用来判断哪本年鉴更新。"""
        return dict(self._src_year)

    def extend(self, recs) -> None:
        for r in recs:
            self.add(r)

    def __len__(self) -> int:
        return len(self.records)

    # ---------- 查询 ----------

    def candidates(self, indicator: str, min_score: float = 0.0) -> list[tuple[float, str]]:
        """返回 [(相似度, 记录库里的指标键)]，按相似度降序。"""
        target = norm_indicator(indicator)
        if not target:
            return []
        ck = (target, float(min_score))
        cached = self._cand_cache.get(ck)
        if cached is not None:
            return cached
        t_nums = _numerals(target)
        scored: list[tuple[float, str]] = []
        for key in self._by_key:
            if key == target:
                scored.append((100.0, key))
                continue
            # 序号冲突（第一产业 vs 第二产业、2019 vs 2020）直接判死，
            # 否则把阈值调低时会把相邻年份/相邻产业的数据错填进去。
            k_nums = _numerals(key)
            if t_nums and k_nums and t_nums != k_nums:
                continue
            s = max(
                fuzz.token_set_ratio(target, key),
                fuzz.partial_ratio(target, key) * 0.97,
            )
            if s >= min_score:
                scored.append((float(s), key))
        scored.sort(key=lambda x: (-x[0], len(x[1])))
        self._cand_cache[ck] = scored
        return scored

    def _order(self, recs: list[Record], policy: str) -> list[Record]:
        """决定同一年份有多条记录时，哪条排前面。"""
        if policy == "first":
            return sorted(recs, key=lambda r: r.seq)
        if policy == "last":
            return sorted(recs, key=lambda r: -r.seq)
        # 默认 latest：先看哪本年鉴更新（覆盖到的最新年份更大），
        # 同年份的两本（同一年鉴的不同篇）按读入顺序，先读的优先。
        return sorted(recs, key=lambda r: (-self._src_year.get(r.source or "", 0), r.seq))

    def resolve(self, indicator: str, year: int, min_score: float = 82.0,
                policy: str = "latest") -> Match:
        """查找 (指标, 年份)，把冲突一起带回来。"""
        cands = self.candidates(indicator, min_score=min(min_score, 60))
        for score, key in cands:
            recs = [r for r in self._by_key[key] if r.year == year and r.value is not None]
            if not recs:
                continue
            if score < min_score:
                return Match(None, score, recs[0].indicator)
            ordered = self._order(recs, policy)
            chosen, alts = ordered[0], ordered[1:]
            others = [r for r in alts if not _same_value(chosen, r)]
            return Match(chosen, score, chosen.indicator, others, bool(others))
        return Match(None, 0.0, "")

    def find(self, indicator: str, year: int, min_score: float = 82.0,
             policy: str = "latest") -> tuple[Record | None, float, str]:
        """兼容老接口：查找 (指标, 年份) 的值。返回 (记录, 相似度, 匹配到的指标名)。"""
        m = self.resolve(indicator, year, min_score=min_score, policy=policy)
        return m.record, m.score, m.matched_name

    def years_for(self, indicator: str, min_score: float = 82.0) -> list[int]:
        cands = self.candidates(indicator, min_score=min_score)
        years: set[int] = set()
        for score, key in cands:
            if score < min_score:
                continue
            for rec in self._by_key[key]:
                years.add(rec.year)
        return sorted(years)

    def all_indicator_names(self) -> list[str]:
        return sorted({r.indicator for r in self.records})

    # ---------- 落盘 ----------

    def save_csv(self, path: str | Path) -> Path:
        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        with p.open("w", newline="", encoding="utf-8-sig") as f:
            w = csv.DictWriter(f, fieldnames=FIELDS, extrasaction="ignore")
            w.writeheader()
            for r in sorted(self.records, key=lambda x: (x.key, x.year)):
                w.writerow(r.to_row())
        return p

    @classmethod
    def load_csv(cls, path: str | Path) -> "RecordStore":
        store = cls()
        with Path(path).open("r", encoding="utf-8-sig", newline="") as f:
            for row in csv.DictReader(f):
                try:
                    year = int(float(row.get("year") or 0))
                except ValueError:
                    continue
                val = row.get("value")
                try:
                    value = float(val) if val not in (None, "", "None") else None
                except ValueError:
                    value = None
                page = row.get("page")
                store.add(Record(
                    indicator=row.get("indicator", ""),
                    year=year,
                    value=value,
                    unit=row.get("unit") or None,
                    source=row.get("source", ""),
                    page=int(page) if page and page.isdigit() else None,
                    table=row.get("table", ""),
                    layout=row.get("layout", ""),
                    raw=row.get("raw", ""),
                ))
        return store
