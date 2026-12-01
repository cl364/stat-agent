"""把“一堆带坐标的文字”还原成表格二维数组。

两个场景共用这一层：
  * PDF 没有表格线时，pdfplumber 的 extract_tables() 会返回空 —— 用每个词的
    x 坐标重新拼列。
  * 图片 OCR 只给出散落的字块 —— 同样靠坐标拼列。

拼列用的是“空白投影法”：把所有词在 x 轴上覆盖的区间合并，剩下的大间隙就是
列的分界线。这比“按左边界聚类”稳，因为中文单字词的左边界本来就是一个字一个
位置，直接聚类会把每个字当成一列。
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from statistics import median


@dataclass
class Word:
    text: str
    x0: float
    x1: float
    top: float
    bottom: float

    @property
    def cx(self) -> float:
        return (self.x0 + self.x1) / 2

    @property
    def cy(self) -> float:
        return (self.top + self.bottom) / 2

    @property
    def height(self) -> float:
        return self.bottom - self.top


def _char_width(words: list[Word]) -> float:
    """估一个全角字的宽度。

    中文表格里字宽≈字高（CJK 方块字），所以用词高的中位数最稳；
    用“宽度/字数”会被标点、数字这类窄词带偏，进而把一列劈成两列。
    """
    heights = [w.height for w in words if w.height > 0]
    if heights:
        return median(heights) * 0.9
    ratios = []
    for w in words:
        n = len(w.text.replace(" ", "")) or 1
        if w.x1 > w.x0:
            ratios.append((w.x1 - w.x0) / n)
    if not ratios:
        return 8.0
    ratios.sort()
    return ratios[len(ratios) // 2]


def group_lines(words: list[Word], tol_ratio: float = 0.55) -> list[list[Word]]:
    """按 y 坐标分行（同一行内按 x 排序）。"""
    if not words:
        return []
    heights = [w.height for w in words if w.height > 0]
    tol = (median(heights) * tol_ratio) if heights else 4.0
    ordered = sorted(words, key=lambda w: (w.cy, w.x0))
    lines: list[list[Word]] = []
    for w in ordered:
        if lines and abs(w.cy - lines[-1][0].cy) <= tol:
            lines[-1].append(w)
        else:
            lines.append([w])
    for line in lines:
        line.sort(key=lambda w: w.x0)
    return lines


def column_bands(words: list[Word], gap_factor: float = 1.0) -> list[tuple[float, float]]:
    """空白投影：合并词覆盖区间，宽于 gap_factor 个字宽的间隙切开 → 列区间。"""
    if not words:
        return []
    cw = _char_width(words)
    gap_thr = max(2.0, gap_factor * cw)
    spans = sorted(((w.x0, w.x1) for w in words if w.x1 > w.x0),
                   key=lambda p: p[0])
    bands: list[list[float]] = []
    for s, e in spans:
        if bands and s - bands[-1][1] <= gap_thr:
            bands[-1][1] = max(bands[-1][1], e)
        else:
            bands.append([float(s), float(e)])
    return [(b[0], b[1]) for b in bands]


def _band_index(bands: list[tuple[float, float]], x: float) -> int:
    for i, (s, e) in enumerate(bands):
        if s - 1 <= x <= e + 1:
            return i
    # 落到间隙里：取左右最近的列
    best, best_d = 0, float("inf")
    for i, (s, e) in enumerate(bands):
        d = min(abs(x - s), abs(x - e))
        if d < best_d:
            best, best_d = i, d
    return best


def to_matrix(words: list[Word], gap_factor: float = 1.0) -> list[list[str]]:
    """词 → 二维字符串数组（首行通常是表头）。"""
    if not words:
        return []
    lines = group_lines(words)
    bands = column_bands(words, gap_factor=gap_factor)
    if not lines or not bands:
        return []

    matrix: list[list[str]] = []
    for line in lines:
        buckets: list[list[Word]] = [[] for _ in bands]
        for w in line:
            buckets[_band_index(bands, w.cx)].append(w)
        row = ["".join(x.text for x in sorted(b, key=lambda x: x.x0)).strip() for b in buckets]
        if any(row):
            matrix.append(row)

    # 去掉全空的列
    if matrix:
        width = len(matrix[0])
        keep = [j for j in range(width) if any(r[j] for r in matrix)]
        if keep and len(keep) < width:
            matrix = [[r[j] for j in keep] for r in matrix]
    return matrix


def matrix_to_text(matrix: list[list[str]]) -> str:
    return "\n".join("  ".join(c for c in row if c) for row in matrix)


# ---------------------------------------------------------------- 数字锚定的列
#
# 统计表有个天然特征：数字列是对齐的，而且每一列都是数字。
# 用“数字的中心位置”聚类出列，比按整体空白投影稳得多 —— 因为第一列的中文
# 指标名可以很长，会一直顶到第二列，把空白投影撑没（“地区生产总值（亿元）934.65”）。

_NUM_CELL_RE = re.compile(r"^[\d,，.．\-—%％]+$")


def _is_number_word(text: str) -> bool:
    import unicodedata

    t = unicodedata.normalize("NFKC", text).strip()
    return bool(t) and bool(_NUM_CELL_RE.match(t)) and any(ch.isdigit() for ch in t)


def to_matrix_anchored(words: list[Word], tol_factor: float = 2.2) -> list[list[str]]:
    """用数字列的位置锚定表格：行按 y 分组，列按数字中心聚类。"""
    nums = [w for w in words if _is_number_word(w.text)]
    if len(nums) < 4:
        return to_matrix(words)

    lines = group_lines(words)
    cw = _char_width(words)
    tol = max(4.0, tol_factor * cw)

    xs = sorted(w.cx for w in nums)
    groups: list[list[float]] = [[xs[0]]]
    for x in xs[1:]:
        if x - groups[-1][-1] <= tol:
            groups[-1].append(x)
        else:
            groups.append([x])
    centers = [sum(g) / len(g) for g in groups]

    # 太窄的列（只有一两个数字）并到最近的列，避免把数字拆成两列
    if len(centers) > 1:
        merged = [centers[0]]
        for c in centers[1:]:
            if c - merged[-1] < tol:
                merged[-1] = (merged[-1] + c) / 2
            else:
                merged.append(c)
        centers = merged

    first = centers[0]
    matrix: list[list[str]] = []
    for line in lines:
        row: list[list[Word]] = [[] for _ in range(len(centers) + 1)]
        for w in line:
            is_num = _is_number_word(w.text)
            if not is_num and w.x1 <= first - 0.35 * cw:
                row[0].append(w)
                continue
            # 数字按中心对齐（右对齐也能对上）；表头文字也按中心 ——
            # 年鉴的表头是“压在列上方居中”的，按左边缘会整体偏到左一列去。
            key = w.cx
            idx = min(range(len(centers)), key=lambda i: abs(centers[i] - key))
            row[idx + 1].append(w)
        text = ["".join(x.text for x in sorted(b, key=lambda x: x.x0)).strip() for b in row]
        if any(text):
            matrix.append(text)
    return matrix
