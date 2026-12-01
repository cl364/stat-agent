"""表格解释器：把 pdfplumber / openpyxl 拿到的一堆单元格，翻译成 (指标, 年份, 数值)。

年鉴里的时间序列表基本只有两种版式：

  A. 年份为行（最常见）
        年份 | 地区生产总值 | 第一产业 | 第二产业 | 第三产业
        2019 |  54235.2    | 4635.4  | ...
  B. 年份为列
        指标        | 2019    | 2020    | 2021
        地区生产总值 | 54235.2 | ...

interpret() 自动判别版式并抽记录；判别不出来就整张表跳过（不猜，避免脏数据）。
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from .normalize import is_pure_number, parse_number, parse_year, split_unit, norm_text
from .normalize import UNIT_FACTORS
from .records import Record

JUNK_LABEL_RE = re.compile(r"^(注|说明|资料来源|数据来源|来源|备注|单位)[:：]?")
TITLE_HINT_RE = re.compile(r"^\s*(表\s*\d|表\s*[一二三四五六七八九十]|\d+\s*[-－—]\s*\d+|.*年鉴.*表)")
FOOTNOTE_RE = re.compile(r"^[\*①②③④⑤⑥⑦⑧⑨⑩]")


@dataclass
class TableMeta:
    source: str = ""
    page: int | None = None
    title: str = ""


def _cell(v) -> str:
    if v is None:
        return ""
    s = str(v).replace("\n", " ").strip()
    s = re.sub(r"\s+", " ", s)
    return s


def _numeric_ratio(cells: list[str]) -> float:
    if not cells:
        return 0.0
    hit = sum(1 for c in cells if c and parse_number(c) is not None)
    return hit / len(cells)


def _forward_fill(cells: list[str], max_gap: int = 0) -> list[str]:
    """表头横向合并单元格 → 向右补齐。

    但只补“短缺口”：年鉴的双语表头常用「左一个标题、右一个标题」的写法
    （如第 4 行左边是“生产”、右边是“人均”），一路补齐会把“生产”铺满整行，
    拼出「生产 第一产业 （万元） 市」这种脏指标名。
    """
    out: list[str] = []
    last = ""
    gap = 0
    for c in cells:
        if c:
            last = c
            gap = 0
            out.append(c)
        elif last and gap < max_gap:
            gap += 1
            out.append(last)
        else:
            gap = 0
            out.append("")
    return out


def _header_matrix(raw_rows: list[list[str]]) -> list[list[str]]:
    """表头行 → 补齐横向合并后的矩阵。

    标题行（整行只有一个表名）先剔掉再补齐，否则 forward-fill 会把表名
    铺满所有列，拼出「表2-1全省生产总值 地区生产总值（亿元）」这种脏指标名。
    """
    keep = [r for r in raw_rows if sum(1 for c in r if c) >= 2]
    if not keep:
        return []
    return [_forward_fill(r) for r in keep]


def _stack_headers(header_rows: list[list[str]]) -> list[str]:
    """多行表头按列纵向拼接，去重相邻重复词。"""
    if not header_rows:
        return []
    ncol = max(len(r) for r in header_rows)
    cols: list[str] = []
    for j in range(ncol):
        parts: list[str] = []
        for r in header_rows:
            c = r[j] if j < len(r) else ""
            if c and (not parts or parts[-1] != c):
                parts.append(c)
        cols.append(" ".join(parts).strip())
    return cols


def _is_header_row(cells: list[str], first_col_budget: int = 1) -> bool:
    nonempty = [c for c in cells if c]
    if not nonempty:
        return False
    # 标题行（整行只有一个表名）也算表头，否则它会把“年份行”挤进数据区
    if len(nonempty) == 1:
        return not is_pure_number(nonempty[0])
    if len(nonempty) < 2:
        return False
    num = sum(1 for c in nonempty if is_pure_number(c) and parse_year(c) is None)
    if num / len(nonempty) > 0.5:
        return False
    return True


def _detect(rows: list[list[str]], meta: TableMeta) -> tuple[str, list[int], int] | None:
    """返回 (layout, 年份所在列/行索引集合, 表头行数)。"""
    if len(rows) < 2:
        return None

    # 找表头结束位置：从顶部连续的非数据行
    n_header = 0
    for r in rows[:4]:
        if _is_header_row(r):
            n_header += 1
        else:
            break
    if n_header == 0:
        n_header = 1 if len(rows) > 2 else 0
    if n_header >= len(rows):
        return None

    body = rows[n_header:]

    # A 版式：多个数据行以年份开头
    row_year_hits = []
    for r in body:
        for c in r[:2]:
            y = parse_year(c)
            if y:
                row_year_hits.append(y)
                break
        else:
            continue
    if len(row_year_hits) >= 2:
        return ("rows", sorted(set(row_year_hits)), n_header)

    # B 版式：某个表头行里有多个年份
    for hr in rows[: max(n_header, 1)]:
        yrs = [parse_year(c) for c in hr]
        idxs = [i for i, y in enumerate(yrs) if y]
        if len(idxs) >= 2:
            return ("cols", idxs, n_header)

    return None


def interpret(rows: list[list[str]], meta: TableMeta, fallback_year: int | None = None) -> list[Record]:
    rows = [[_cell(c) for c in r] for r in rows if any(_cell(c) for c in r)]
    if len(rows) < 2:
        return []
    det = _detect(rows, meta)
    if not det:
        # 表里没有年份维度（某一年的截面表）→ 用推定年份，整表算同一年的数据
        if fallback_year:
            return _interpret_single_year(rows, meta, fallback_year)
        return []
    layout, _hits, n_header = det

    raw_header_rows = rows[:n_header]
    header_rows = _header_matrix(raw_header_rows)
    body = rows[n_header:]

    if layout == "rows":
        return _interpret_rows_as_years(header_rows, body, meta)
    # 年份行必须用原始单元格，否则被横向合并的年份会被 forward-fill 复制到多列
    return _interpret_cols_as_years(raw_header_rows, body, meta)


def _strip_bilingual(label: str) -> str:
    """'郑州市Zhengzhou' → '郑州市'；纯英文的保持原样。"""
    if not label:
        return label
    m = re.search(r"[A-Za-z]", label)
    if m and re.search(r"[\u4e00-\u9fa5]", label):
        head = label[:m.start()].strip(" 　·-—")
        return head or label
    return label


def _units_by_column(header_rows: list[list[str]], ncol: int) -> dict[int, str]:
    """按列位置给单位赋值：表头里出现（万元）/（元）这种，从它那一列开始，
    一直管到下一个单位出现之前的所有数字列。"""
    marks: list[tuple[int, str]] = []
    for r in header_rows:
        for j, cell in enumerate(r):
            if not cell:
                continue
            t = re.sub(r"[（()）\\s]", "", cell)
            if t in UNIT_FACTORS:
                marks.append((j, t))
    if not marks:
        return {}
    marks.sort(key=lambda x: x[0])
    out: dict[int, str] = {}
    for j in range(ncol):
        chosen = None
        for col, unit in marks:
            if col <= j:
                chosen = unit
        if chosen:
            out[j] = chosen
    return out


EN_UNIT = {"yuan": "元", "rmb": "元", "10 000 yuan": "万元", "10000 yuan": "万元",
           "10 000 units": "", "unit": "个", "%": "%"}


def _head_name_unit(text: str) -> tuple[str, str]:
    """从表头单元格里拆出（名字, 单位）：括号里的单位不管在开头还是结尾都认。"""
    t = _strip_bilingual(text or "")
    units = re.findall(r"[（(]([^（）()]{1,12})[）)]", t)
    name = re.sub(r"[（(][^（）()]{1,12}[）)]", " ", t)
    name, unit = split_unit(name)
    name = re.sub(r"\s+", "", name)
    if not unit:
        for u in units:
            u = u.strip()
            if u in UNIT_FACTORS:
                unit = u
                break
            if u.lower() in EN_UNIT:
                unit = EN_UNIT[u.lower()]
                break
    return name, (unit or "")


HENAN_CITIES = [
    "郑州市", "开封市", "洛阳市", "平顶山市", "安阳市", "鹤壁市", "新乡市", "焦作市", "濮阳市",
    "许昌市", "漯河市", "三门峡市", "南阳市", "商丘市", "信阳市", "周口市", "驻马店市", "济源市",
]
_TOTAL_RE = re.compile(r"^(全省|全省合计|合计|总计|全省总计|全省合计|河南省)$")


def _city_core(s: str) -> str:
    return re.sub(r"(市|地区|示范区|自治州|盟|县|区)$", "", s.strip())


def _city_score(a: str, b: str) -> float:
    """两个城市名有多像：0–100。容忍错字/丢字，但不许只靠一个“阳”字蒙混。"""
    from rapidfuzz import fuzz

    ca, cb = _city_core(a), _city_core(b)
    if not ca or not cb:
        return 0.0
    if ca == cb:
        return 99.0
    base = fuzz.ratio(ca, cb)
    bonus = 15.0 if ca[0] == cb[0] else 0.0
    penalty = 10.0 * abs(len(ca) - len(cb))
    return max(0.0, min(98.0, base + bonus - penalty))


_CJK_ONLY = re.compile(r"[^\u4e00-\u9fff]+")


def _snap_city_labels(rows: list[dict]) -> list[int]:
    """把被 OCR 抠坏的城市名改回标准名；顺手标出纯噪声行。

    只在这张表明显就是「河南 18 市」时动手：至少一半的行能对上名单，
    否则不动（免得把别的省份的表改坏）。返回应该丢掉的行号。
    """
    if len(rows) < 4:
        return []
    labels = [r["label"] for r in rows]
    hits = sum(1 for lb in labels
               if _TOTAL_RE.match(norm_text(lb))
               or max(_city_score(lb, c) for c in HENAN_CITIES) >= 80)
    if hits / len(labels) < 0.5:
        return []

    ptr = 0
    drop: list[int] = []
    for i, row in enumerate(rows):
        raw = row["label"]
        # 去掉 !9 之类的杂质再比对
        clean = _CJK_ONLY.sub("", raw) or raw
        if _TOTAL_RE.match(norm_text(clean)):
            row["label"] = "全省"
            continue
        window = HENAN_CITIES[ptr:ptr + 4] or HENAN_CITIES
        best, best_s, best_k = None, 0.0, None
        for k, cand in enumerate(window, start=ptr):
            s = _city_score(clean, cand)
            if s > best_s:
                best, best_s, best_k = cand, s, k
        if best and best_s >= 55:
            row["label"] = best
            ptr = (best_k if best_k is not None else ptr) + 1
        else:
            drop.append(i)          # 对不上任何市，也不是“全省” → 噪声行
    return drop


def _looks_like_block_header(row: list[str]) -> bool:
    cells = [c for c in row if c]
    if not cells:
        return True
    nums = [parse_number(c) for c in cells if is_pure_number(c)]
    if not nums:
        return True
    years = sum(1 for v in nums if v is not None and 1900 <= v <= 2100 and float(v).is_integer())
    return years >= 2 and years / len(nums) >= 0.6


def to_block(matrix: list[list[str]], meta: TableMeta,
             year: int | None = None) -> dict | None:
    """把一张表还原成「行=类别，列=指标」的矩阵，用于原样导出。

    长表（每条记录一行）适合填模板；这里要的是**照着年鉴的样子排**：
    一行一个市，一列一个指标，表头用表里原本的字。
    """
    rows = [[_cell(c) for c in r] for r in matrix if any(_cell(c) for c in r)]
    if len(rows) < 3:
        return None
    ncol = max(len(r) for r in rows)
    for r in rows:
        r.extend([""] * (ncol - len(r)))

    n_header = 0
    for r in rows:
        if not _looks_like_block_header(r):
            break
        n_header += 1
    if n_header == 0:
        n_header = 1                      # 第一行就是表头（年份做列名）
    if n_header >= len(rows) - 1:
        return None

    header_rows = _header_matrix(rows[:n_header])
    headers = _stack_headers(header_rows)
    col_units = _units_by_column(header_rows, ncol)
    data = rows[n_header:]

    enough = max(2, len(data) * 0.5)
    num_share = [sum(1 for r in data if is_pure_number(r[j])) for j in range(ncol)]
    value_cols = [j for j in range(ncol) if num_share[j] >= enough]
    text_cols = [j for j in range(ncol) if num_share[j] < enough]
    if not value_cols:
        return None
    if text_cols:
        # 文字列可能不止一个（最左边常常是空列，城市名在第二列）→ 取内容最多的那列
        label_cols = [max(text_cols, key=lambda j: sum(1 for r in data if r[j]))]
    else:
        label_cols = [value_cols[0]]      # 全是数字：拿第一列当行标题（年份表）
        value_cols = value_cols[1:]
    if not value_cols:
        return None
    first_num = min(value_cols)
    numeric_cols = value_cols

    columns = []
    for j in numeric_cols:
        name, unit = _head_name_unit(headers[j] if j < len(headers) else "")
        unit = unit or col_units.get(j) or ""
        # 表头只有“（万元）”这种纯单位括号 → 名字其实是空
        m = re.fullmatch(r"[（(]\s*([^（）()]{1,8})\s*[）)]", name or "")
        if m and (m.group(1) in UNIT_FACTORS or m.group(1) == unit):
            name = ""
        if not name and j == first_num and label_cols:
            # 第一列的指标名常常被并进了“市/地区”那栏（生产/总值 这种竖排标题）
            parts = []
            for jj in label_cols:
                for tok in re.split(r"\s+", headers[jj] if jj < len(headers) else ""):
                    tok = _strip_bilingual(tok)
                    if len(tok) >= 2 and all("\u4e00" <= ch <= "\u9fff" for ch in tok):
                        parts.append(tok)
            name = "".join(dict.fromkeys(parts))
        if not name:
            name = f"数值（{unit}）" if unit else f"第{j + 1}列"
        columns.append({"name": name, "unit": unit})

    # 纯年份表（时间序列）：单位只在某一列出现过一次，推广到所有列
    if columns and all(re.fullmatch(r"(19|20)\d{2}", c["name"] or "") for c in columns):
        found = {c["unit"] for c in columns if c["unit"]}
        if len(found) == 1:
            only = found.pop()
            for c in columns:
                c["unit"] = only

    out_rows: list[dict] = []
    for r in data:
        label = next((r[j] for j in label_cols if r[j]), "")
        label = _strip_bilingual(re.sub(r"\s+", "", label))
        if not label or JUNK_LABEL_RE.match(norm_text(label)):
            continue
        values = [parse_number(r[j]) for j in numeric_cols]
        if all(v is None for v in values):
            continue
        out_rows.append({"label": label, "values": values})

    # OCR 常把城市名抠坏（鹤璧市 / 正顶山市 / 开市 / 漯市），
    # 对着河南 18 市的名单按“顺序+相似度”纠正一遍，否则导入时这几行对不上。
    drop = _snap_city_labels(out_rows)
    if drop:
        out_rows = [r for i, r in enumerate(out_rows) if i not in set(drop)]

    if len(out_rows) < 2:
        return None
    return {
        "title": meta.title or f"第{meta.page}页",
        "source": meta.source,
        "page": meta.page,
        "year": year,
        "columns": columns,
        "rows": out_rows,
    }


def _interpret_single_year(rows: list[list[str]], meta: TableMeta, year: int) -> list[Record]:
    """整张表只有一年的数据：表头给指标名/单位，每行一个指标。"""
    ncol = max(len(r) for r in rows)
    # 表头有多高？一直数到第一行出现数字为止（中英混排的多层表头常常有 8~12 行）
    n_header = 0
    for r in rows:
        if any(is_pure_number(c) for c in r):
            break
        n_header += 1

    header_rows = _header_matrix(rows[:n_header])
    headers = _stack_headers(header_rows)
    col_units = _units_by_column(header_rows, ncol)
    body = rows[n_header:] if n_header else rows

    out: list[Record] = []
    for r in body:
        label = ""
        num_cols: list[int] = []
        for j, c in enumerate(r):
            if not c:
                continue
            if is_pure_number(c):
                num_cols.append(j)
            elif not label:
                label = c
        if not label or not num_cols:
            continue
        if JUNK_LABEL_RE.match(norm_text(label)) or TITLE_HINT_RE.match(label):
            continue
        name, unit = split_unit(_strip_bilingual(label))
        name = _strip_bilingual(name)
        if not name:
            continue
        first = num_cols[0]
        for j in num_cols:
            value = parse_number(r[j] if j < len(r) else "")
            if value is None:
                continue
            # 整表同一年的情况下，单元格里的“1990”更像是残留的年份而非数据
            if 1800 <= value <= 2100 and float(value).is_integer():
                continue
            col_head = headers[j] if j < len(headers) else ""
            col_name, col_unit = split_unit(_strip_bilingual(col_head))
            col_name = re.sub(r"\s+", "", col_name)
            indicator = name
            if j != first and col_name and norm_text(col_name) not in ("", norm_text(name)):
                # 一表多列（如“生产总值 / 第一产业”）→ 拼成“郑州市第一产业”这种可读名字
                indicator = f"{name}{col_name}"
            out.append(Record(
                indicator=indicator, year=year, value=value,
                unit=col_units.get(j) or col_unit or unit,
                source=meta.source, page=meta.page,
                table=meta.title, raw=r[j] if j < len(r) else "", layout="single",
            ))
    return out


def _interpret_rows_as_years(header_rows, body, meta) -> list[Record]:
    headers = _stack_headers(header_rows)
    ncol = max([len(headers)] + [len(r) for r in body])
    out: list[Record] = []
    # 判断第一列是否是“年份列”
    year_col = 0
    for j in range(min(2, ncol)):
        if any(parse_year(r[j]) for r in body if j < len(r)):
            year_col = j
            break

    for r in body:
        if year_col >= len(r):
            continue
        year = parse_year(r[year_col])
        if not year:
            continue
        # 年份行右侧若还有文字标签（例如“2019年 全省”），忽略
        for j in range(year_col + 1, ncol):
            cell = r[j] if j < len(r) else ""
            value = parse_number(cell)
            if value is None:
                continue
            raw_header = headers[j] if j < len(headers) else ""
            name, unit = split_unit(raw_header)
            if not name:
                continue
            out.append(Record(
                indicator=name,
                year=year,
                value=value,
                unit=unit,
                source=meta.source,
                page=meta.page,
                table=meta.title,
                raw=cell,
                layout="rows",
            ))
    return out


def _interpret_cols_as_years(header_rows, body, meta) -> list[Record]:
    # 找到含年份最多的那一行作为年份行
    best_row, best_map = None, {}
    for hr in header_rows:
        years = {i: parse_year(c) for i, c in enumerate(hr)}
        years = {i: y for i, y in years.items() if y}
        if len(years) > len(best_map):
            best_row, best_map = hr, years
    if not best_map:
        return []

    first_year_col = min(best_map)
    # 指标名 = 年份行左侧所有列拼接（多级行标签）
    label_cols = list(range(first_year_col))
    out: list[Record] = []
    last_label = ""

    for r in body:
        parts = []
        for j in label_cols:
            if j < len(r) and r[j]:
                parts.append(r[j])
        label = " ".join(parts).strip()
        if label:
            last_label = label
        elif last_label:
            label = last_label  # 纵向合并的续行
        if not label:
            continue
        if JUNK_LABEL_RE.match(norm_text(label)):
            continue
        if parse_number(label) is not None and not re.search(r"[\u4e00-\u9fa5]", label):
            continue

        name, unit = split_unit(label)
        for col, year in best_map.items():
            cell = r[col] if col < len(r) else ""
            value = parse_number(cell)
            if value is None:
                continue
            out.append(Record(
                indicator=name,
                year=year,
                value=value,
                unit=unit,
                source=meta.source,
                page=meta.page,
                table=meta.title,
                raw=cell,
                layout="cols",
            ))
    return out


def guess_title(page_text: str, fallback: str = "") -> str:
    """从页面文字里猜表名：优先含‘表 x-y’的行，其次最长的非数字行。"""
    lines = [l.strip() for l in (page_text or "").splitlines() if l.strip()]
    for l in lines[:12]:
        if TITLE_HINT_RE.match(l) and len(l) <= 60:
            return l
    for l in lines[:6]:
        if len(l) >= 4 and not is_pure_number(l) and re.search(r"[\u4e00-\u9fa5]", l):
            return l[:60]
    return fallback


def guess_title_from_words(words, fallback: str = "") -> str:
    """扫描件没有文字层时，用 OCR 出来的前几行猜表名。"""
    from .layout import group_lines

    lines = group_lines(words)
    texts = []
    for line in lines[:8]:
        t = "".join(w.text for w in sorted(line, key=lambda x: x.x0)).strip()
        if len(t) >= 3 and not is_pure_number(t):
            texts.append(t)
    for t in texts:
        if TITLE_HINT_RE.match(t):
            return t[:60]
    return texts[0][:60] if texts else fallback
