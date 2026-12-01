"""扫描版 PDF 的处理：判断文字层是否可信，不可信就渲染成图重新 OCR。

背景：很多年鉴 PDF 是「扫描图 + 生产方用某个 OCR 软件压的文字层」。那层文字
常常是错的（“1491.19”→“149L19”，“1990”→“1”），直接拿来用比不用更糟。
这里做三件事：
  1. 给每页文字层打分，低于阈值就判定不可信；
  2. 用 pypdfium2 渲染该页，交给 RapidOCR 重新识别；
  3. 结果按页缓存，第二次分析不用重跑。
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from .layout import Word

# 统计年鉴里的高频字，用来判断“这段文字像不像正经中文”
COMMON = set(
    "年月日合计单位万元亿元增减长比重第一二三四五六七八九十百千个城乡村居民人均生产总值"
    "收入农林牧渔业工业建筑批发零售住宿餐饮交通运输邮政信息金融房地产租赁商务服务科研"
    "技术水利环境公共管理教育卫生社会保障文化体育娱乐设施其他其中全省全国地区指标数值"
    "年末期末总值指数价格消费投资出口进口财政税收存款贷款人口就业职工工资农民城镇居民"
)
LATIN = set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ")


def text_quality(text: str) -> float:
    """0..1。真实中文正文通常 > 0.55；扫描件里压进去的坏 OCR 层通常 < 0.4。"""
    t = (text or "").strip()
    if len(t) < 20:
        return 0.0
    n = len(t)
    cjk = sum(1 for ch in t if "\u4e00" <= ch <= "\u9fff")
    digits = sum(1 for ch in t if ch.isdigit())
    latin = sum(1 for ch in t if ch in LATIN)
    useful = (cjk + digits) / n

    common_hit = sum(1 for ch in t if ch in COMMON)
    cover = common_hit / max(1, cjk)

    # 乱码特征：拉丁字母和汉字紧挨着（"D哈sign"、"s此加dustri"）
    mixed = 0
    for i in range(n - 1):
        a, b = t[i], t[i + 1]
        if (a in LATIN and "\u4e00" <= b <= "\u9fff") or ("\u4e00" <= a <= "\u9fff" and b in LATIN):
            mixed += 1
    mixed_ratio = mixed / n

    score = 0.45 * useful + 0.45 * min(1.0, cover * 1.6) - 3.0 * mixed_ratio
    return max(0.0, min(1.0, score))


class PageOcr:
    """按需渲染 + OCR，带磁盘缓存。"""

    def __init__(self, pdf_path: Path, cache_dir: Path, dpi: int = 250) -> None:
        self.path = Path(pdf_path)
        self.dpi = dpi
        self.cache_dir = Path(cache_dir)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        st = self.path.stat()
        self.key = hashlib.sha1(
            f"{self.path.resolve()}|{st.st_size}|{int(st.st_mtime)}|{dpi}".encode()
        ).hexdigest()[:12]
        self._pdf = None

    # -- 渲染 --

    def render(self, page_no: int):
        import pypdfium2 as pdfium

        if self._pdf is None:
            self._pdf = pdfium.PdfDocument(str(self.path))
        page = self._pdf[page_no - 1]
        return page.render(scale=self.dpi / 72).to_pil()

    # -- 缓存 --

    def _cache_file(self, page_no: int) -> Path:
        return self.cache_dir / f"{self.key}_p{page_no:04d}.json"

    def cached(self, page_no: int) -> list[Word] | None:
        f = self._cache_file(page_no)
        if not f.exists():
            return None
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
        except Exception:
            return None
        return [Word(text=d[0], x0=d[1], x1=d[2], top=d[3], bottom=d[4]) for d in data]

    def save(self, page_no: int, words: list[Word]) -> None:
        f = self._cache_file(page_no)
        try:
            f.write_text(json.dumps([[w.text, round(w.x0, 1), round(w.x1, 1),
                                      round(w.top, 1), round(w.bottom, 1)] for w in words]),
                         encoding="utf-8")
        except OSError:
            pass

    # -- 主入口 --

    def words(self, page_no: int, on_progress=None) -> list[Word]:
        hit = self.cached(page_no)
        if hit is not None:
            return hit
        from .ocr import OcrUnavailable, ocr_words

        try:
            img = self.render(page_no)
            words = ocr_words(img)
        except OcrUnavailable:
            raise
        except Exception:
            return []
        self.save(page_no, words)
        return words

    def close(self) -> None:
        if self._pdf is not None:
            try:
                self._pdf.close()
            except Exception:
                pass
            self._pdf = None
