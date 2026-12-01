"""文本归一化、年份/数值解析、指标名模糊匹配。

这一层是整个智能体“认字”的地方：年鉴 PDF 抽出来的字符串往往带全角符号、
空格、换行、括号单位、注释上标，必须先洗成可比较的形式。
"""
from __future__ import annotations

import re
import unicodedata

# 数值里可能出现的“空值”符号
NULL_TOKENS = {
    "", "-", "--", "—", "——", "–", "－", "…", "……", ".", "．", "/", "\\",
    "无", "空", "n/a", "na", "nan", "none", "①", "②", "③",
}

# 常见单位及其换算到基准单位的倍数
UNIT_FACTORS: dict[str, tuple[str, float]] = {
    "元": ("元", 1.0),
    "万元": ("元", 1e4),
    "千元": ("元", 1e3),
    "亿元": ("元", 1e8),
    "百万元": ("元", 1e6),
    "人": ("人", 1.0),
    "万人": ("人", 1e4),
    "千人": ("人", 1e3),
    "人/平方公里": ("人/平方公里", 1.0),
    "平方公里": ("平方公里", 1.0),
    "万平方公里": ("平方公里", 1e4),
    "公顷": ("公顷", 1.0),
    "万公顷": ("公顷", 1e4),
    "亩": ("亩", 1.0),
    "万吨": ("吨", 1e4),
    "吨": ("吨", 1.0),
    "万千瓦": ("千瓦", 1e4),
    "万千瓦时": ("千瓦时", 1e4),
    "亿千瓦时": ("千瓦时", 1e8),
    "%": ("%", 1.0),
    "％": ("%", 1.0),
    "个": ("个", 1.0),
    "户": ("户", 1.0),
    "所": ("所", 1.0),
    "张": ("张", 1.0),
    "台": ("台", 1.0),
    "辆": ("辆", 1.0),
    "件": ("件", 1.0),
    "美元": ("美元", 1.0),
    "万美元": ("美元", 1e4),
    "亿美元": ("美元", 1e8),
}

_NUM_RE = re.compile(r"[-+]?\d{1,3}(?:,\d{3})+(?:\.\d+)?|[-+]?\d+(?:\.\d+)?")
_YEAR_RE = re.compile(r"(1[6-9]\d{2}|20\d{2})")

# 表头里要剥掉的尾巴，例如 “地区生产总值（亿元）”“单位：亿元”
_UNIT_PAREN_RE = re.compile(r"[（(]\s*(?:单位[:：]\s*)?([^（）()]{1,16}?)\s*[）)]\s*$")
_UNIT_COLON_RE = re.compile(r"^单位[:：]\s*(.+)$")


def norm_text(s: object) -> str:
    """全角转半角、去所有空白、去首尾标点，用于比较。"""
    if s is None:
        return ""
    t = str(s)
    t = unicodedata.normalize("NFKC", t)
    t = t.replace("\u3000", " ")
    t = re.sub(r"\s+", "", t)
    t = re.sub(r"^[:：、,，\.。;；\-—_]+", "", t)
    t = re.sub(r"[:：、,，\.。;；\-—_]+$", "", t)
    return t


def split_unit(header: object) -> tuple[str, str | None]:
    """把表头拆成 (指标名, 单位)。识别 “XX（亿元）”“单位：亿元”“XX/亿元” 三种写法。"""
    raw = "" if header is None else str(header)
    t = unicodedata.normalize("NFKC", raw)
    t = re.sub(r"\s+", " ", t).strip()

    m = _UNIT_COLON_RE.match(t)
    if m:
        return "", m.group(1).strip()

    m = _UNIT_PAREN_RE.search(t)
    if m:
        candidate = m.group(1).strip()
        # 括号里只有单位（长度短且含单位字或只有符号/字母）才当作单位
        if _looks_like_unit(candidate):
            name = t[: m.start()].strip()
            if name:
                return name, candidate

    m = re.search(r"[/／]\s*([^/／]{1,12})$", t)
    if m and _looks_like_unit(m.group(1)):
        return t[: m.start()].strip(), m.group(1).strip()

    return t, None


def _looks_like_unit(s: str) -> bool:
    if not s or len(s) > 12:
        return False
    if s in UNIT_FACTORS:
        return True
    if re.fullmatch(r"[%％‰‱a-zA-Z㎡m³·³²/]+", s):
        return True
    return any(k in s for k in ("元", "人", "吨", "公顷", "亩", "千瓦", "公里", "平方米", "个", "户"))


def canonical_unit(u: str | None) -> str | None:
    if not u:
        return None
    t = norm_text(u)
    return t or None


_YEAR_IN_TEXT = re.compile(r"((?:19|20)\d{2})\s*年")


def infer_year(*texts: object) -> int | None:
    """从表名/页眉里认年份：'各市生产总值（2004年）' → 2004。

    截面表（整张表只有一年）靠这个打标，比让用户手填靠谱。
    """
    for t in texts:
        if not t:
            continue
        m = _YEAR_IN_TEXT.search(str(t))
        if m:
            y = int(m.group(1))
            if 1900 <= y <= 2100:
                return y
    return None


def parse_year(v: object) -> int | None:
    """从单元格里认出年份。支持 '2019'、'2019年'、'2019 年'、'２０１９'。"""
    if v is None:
        return None
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        iv = int(v)
        if 1000 <= iv <= 2999 and float(v) == iv:
            return iv
        return None
    t = norm_text(v)
    if not t:
        return None
    m = _YEAR_RE.search(t)
    if not m:
        return None
    # 避免把 “2019.5” 之类的数值误判成年份
    rest = t.replace(m.group(1), "").replace("年", "").strip("()（） ")
    if rest and not re.fullmatch(r"[、,，\-—~至到]*", rest):
        return None
    return int(m.group(1))


def parse_number(v: object) -> float | None:
    """把单元格洗成 float。认不出 → None（不是 0，别把空值当 0）。"""
    if v is None:
        return None
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v)
    t = str(v)
    t = unicodedata.normalize("NFKC", t)
    t = re.sub(r"\s+", "", t)
    # 去掉注释上标、脚注符号
    t = re.sub(r"[①②③④⑤⑥⑦⑧⑨⑩\*※△▲#]", "", t)
    if norm_text(t).lower() in NULL_TOKENS:
        return None
    if "%" in t or "％" in t:
        t = t.replace("%", "").replace("％", "")
    m = _NUM_RE.search(t)
    if not m:
        return None
    raw = m.group(0).replace(",", "")
    # 数值后面紧跟中文（如 “54235.2万”）时，量纲由单位字段负责，这里只取数
    try:
        val = float(raw)
    except ValueError:
        return None
    return val


_PURE_NUM_RE = re.compile(r"^[-+]?\d{1,3}(?:,\d{3})*(?:\.\d+)?%?$|^[-+]?\d+(?:\.\d+)?%?$")


def is_pure_number(s: object) -> bool:
    """整个单元格就是一个数（不含中文），用于区分“数据格”和“表名/标签”。"""
    t = norm_text(s)
    return bool(t) and bool(_PURE_NUM_RE.match(t))


def convert_value(value: float, src_unit: str | None, dst_unit: str | None) -> tuple[float, bool]:
    """单位换算。返回 (新值, 是否换算过)。同族才换，否则原样返回。"""
    if value is None:
        return value, False
    su, du = canonical_unit(src_unit), canonical_unit(dst_unit)
    if not su or not du or su == du:
        return value, False
    a, b = UNIT_FACTORS.get(su), UNIT_FACTORS.get(du)
    if not a or not b or a[0] != b[0]:
        return value, False
    return value * a[1] / b[1], True


def norm_indicator(s: object) -> str:
    """指标名归一化：去空白、去单位、去掉“其中/合计/全省”这类结构词。"""
    name, _unit = split_unit(s)
    t = norm_text(name)
    if not t:
        t = norm_text(s)
    t = re.sub(r"[（(][^（）()]*[）)]", "", t)  # 二次清掉括号注释
    for prefix in ("其中:", "其中：", "其中", "合计:", "合计", "全省:", "全省", "全省合计"):
        if t.startswith(prefix):
            t = t[len(prefix):]
    return t
