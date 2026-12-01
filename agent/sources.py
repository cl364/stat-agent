"""各类来源 → 记录库。PDF / Excel / 图片 / 纯文本 四种入口。"""
from __future__ import annotations

import csv
import re
from pathlib import Path

from .layout import Word, group_lines, to_matrix, to_matrix_anchored
from .normalize import infer_year, is_pure_number
from .records import Record, RecordStore
from .tables import (TITLE_HINT_RE, TableMeta, guess_title, guess_title_from_words,
                     interpret, to_block)

SUPPORTED = {".pdf", ".xlsx", ".xlsm", ".xls", ".csv", ".png", ".jpg", ".jpeg", ".bmp", ".webp", ".tif", ".tiff", ".txt", ".md"}
IMAGE_EXT = {".png", ".jpg", ".jpeg", ".bmp", ".webp", ".tif", ".tiff"}

# 文字层质量低于这个值就当作不可信，改走图像 OCR
QUALITY_TH = 0.45


def _log_noop(msg: str) -> None:
    pass


# ---------------------------------------------------------------- PDF

def _words_of(page) -> list[Word]:
    out = []
    try:
        for w in page.extract_words():
            out.append(Word(text=w["text"], x0=float(w["x0"]), x1=float(w["x1"]),
                            top=float(w["top"]), bottom=float(w["bottom"])))
    except Exception:
        pass
    return out


JUNK_TITLE_PREFIX = ("注", "说明", "资料来源", "数据来源", "来源", "备注", "单位：", "单位:")


def _title_above(words: list[Word], top_y: float, fallback: str) -> str:
    """取表格上方最近的文字当表名（一页多表时必备）。

    优先认“表 x-y …”“…表 …”这种标题行；跳过“注：”“说明：”这类注释行，
    否则上一张表的脚注会被当成本表的表名。
    """
    cands = [w for w in words if w.bottom <= top_y + 1]
    if not cands:
        return fallback
    cands.sort(key=lambda w: (-w.bottom, w.x0))
    lines: list[list[Word]] = []
    for w in cands:
        if lines and abs(lines[-1][0].cy - w.cy) < 4:
            lines[-1].append(w)
        else:
            if len(lines) >= 6:
                break
            lines.append([w])

    texts = []
    for line in lines:
        t = "".join(x.text for x in sorted(line, key=lambda x: x.x0)).strip()
        if len(t) >= 3 and not is_pure_number(t):
            texts.append(t)
    for t in texts:
        if TITLE_HINT_RE.match(t) and not t.startswith(JUNK_TITLE_PREFIX):
            return t[:60]
    for t in texts:
        if not t.startswith(JUNK_TITLE_PREFIX):
            return t[:60]
    return fallback


def _pdf_page_tables(page, fallback_title: str) -> list[tuple[str, list[list[str]]]]:
    """抽出本页所有表格，并给每张表配上它自己的表名。

    先按表格线找；找不到再按文字位置重建（很多年鉴是无线表）。
    """
    words = _words_of(page)
    for settings in (
        {},
        {"vertical_strategy": "text", "horizontal_strategy": "text"},
    ):
        try:
            found = page.find_tables(settings) if settings else page.find_tables()
        except Exception:
            found = []
        results: list[tuple[str, list[list[str]]]] = []
        for t in found:
            try:
                rows = t.extract()
            except Exception:
                continue
            if not rows:
                continue
            title = _title_above(words, t.bbox[1], fallback_title)
            results.append((title, rows))
        if results:
            return results
    return []


def extract_pdf(path: str | Path, pages: list[int] | None = None, log=_log_noop,
                on_page=None, ocr_dpi: int = 250, ocr_cache_dir: str | Path | None = None,
                year_hint: int | None = None) -> tuple[RecordStore, list[str]]:
    import pdfplumber

    from .scanned import PageOcr, text_quality

    p = Path(path)
    store = RecordStore()
    notes: list[str] = []
    cache_dir = Path(ocr_cache_dir) if ocr_cache_dir else Path("work") / "ocr_cache"
    ocr: PageOcr | None = None          # 用到才初始化
    ocr_failed = False

    page_year = year_hint
    with pdfplumber.open(p) as pdf:
        total = len(pdf.pages)
        log(f"  共 {total} 页")
        empty_pages = 0
        for i, page in enumerate(pdf.pages, start=1):
            if on_page is not None:
                on_page(i, total)
            if pages and i not in pages:
                continue
            try:
                text = page.extract_text() or ""
            except Exception:
                text = ""
            quality = text_quality(text)
            page_title = guess_title(text, f"{p.stem} 第{i}页") if quality >= QUALITY_TH else ""
            got = 0

            # ---- 文字层不可信（扫描件 / 坏 OCR 层）→ 渲染成图重新 OCR ----
            if quality < QUALITY_TH and not ocr_failed:
                if ocr is None:
                    try:
                        ocr = PageOcr(p, cache_dir, dpi=ocr_dpi)
                    except Exception as e:  # noqa: BLE001
                        ocr_failed = True
                        notes.append(f"无法初始化页面渲染：{e}")
                if ocr is not None:
                    try:
                        words = ocr.words(i)
                    except Exception as e:  # noqa: BLE001
                        ocr_failed = True
                        notes.append(f"第 {i} 页 OCR 失败：{type(e).__name__}: {e}")
                        words = []
                    if words:
                        title = guess_title_from_words(words, page_title or f"{p.stem} 第{i}页")
                        meta = TableMeta(source=p.name, page=i, title=title)
                        py_year = year_hint or infer_year(title) or infer_year(
                            "".join(w.text for w in words[:40]))
                        anchored = to_matrix_anchored(words)
                        recs = interpret(anchored, meta, fallback_year=py_year)
                        store.extend(recs)
                        store.add_block(to_block(anchored, meta, py_year))
                        got = len(recs)
                        if got:
                            log(f"  p{i} 文字层不可信(质量{quality:.2f}) → 图像OCR「{title[:22]}」→ {got} 条")
                        else:
                            empty_pages += 1
                            log(f"  p{i} 已OCR，但没抽出数据（表里没有年份，可填「缺省年份」）")
                        continue

            if not text.strip():
                empty_pages += 1
                notes.append(f"第 {i} 页没有文字层（扫描件？），也没能 OCR 出内容")
                continue

            for title, tbl in _pdf_page_tables(page, page_title):
                meta = TableMeta(source=p.name, page=i, title=title)
                py_year = year_hint or infer_year(title)
                recs = interpret(tbl, meta, fallback_year=py_year)
                store.extend(recs)
                store.add_block(to_block(tbl, meta, py_year))
                if recs:
                    got += len(recs)
                    log(f"  p{i} 「{title[:26]}」→ {len(recs)} 条")
            if got == 0:
                words = _words_of(page)
                if words:
                    meta = TableMeta(source=p.name, page=i, title=page_title)
                    py_year = year_hint or infer_year(page_title) or infer_year(text[:300])
                    anchored = to_matrix_anchored(words)
                    recs = interpret(anchored, meta, fallback_year=py_year)
                    store.extend(recs)
                    store.add_block(to_block(anchored, meta, py_year))
                    if recs:
                        got = len(recs)
                        log(f"  p{i} 「{page_title[:26]}」→ {got} 条（按文字坐标重建）")
            if got == 0:
                empty_pages += 1
    if ocr is not None:
        ocr.close()
    if empty_pages and len(store) == 0:
        notes.append(
            f"共 {empty_pages} 页没抽出数据：表里找不到“年份”列。"
            f"如果这些是某一年的截面表，请在“缺省年份”里填上那一年（如 2004）再分析一次。"
        )
    return store, notes


# ---------------------------------------------------------------- Excel

def extract_excel(path: str | Path, log=_log_noop) -> RecordStore:
    from openpyxl import load_workbook

    p = Path(path)
    store = RecordStore()
    wb = load_workbook(p, data_only=True, read_only=True)
    try:
        for ws in wb.worksheets:
            rows: list[list[str]] = []
            for row in ws.iter_rows(values_only=True):
                cells = ["" if c is None else str(c) for c in row]
                if any(c.strip() for c in cells):
                    rows.append(cells)
            if not rows:
                continue
            meta = TableMeta(source=f"{p.name}#{ws.title}", page=None, title=ws.title)
            recs = interpret(rows, meta)
            store.extend(recs)
            store.add_block(to_block(rows, meta, infer_year(ws.title)))
            if recs:
                log(f"  工作表「{ws.title}」→ {len(recs)} 条")
    finally:
        wb.close()
    return store


# ---------------------------------------------------------------- 文本

_CELL_SPLIT = re.compile(r"\t+|\s{2,}")


def extract_text(path: str | Path, log=_log_noop) -> RecordStore:
    p = Path(path)
    store = RecordStore()
    raw = p.read_text(encoding="utf-8", errors="ignore")
    rows = [[c.strip() for c in _CELL_SPLIT.split(line.strip())] if line.strip() else []
            for line in raw.splitlines()]
    rows = [r for r in rows if r]
    if not rows:
        return store
    meta = TableMeta(source=p.name, title=p.stem)
    store.extend(interpret(rows, meta))
    if store.records:
        log(f"  「{p.stem}」→ {len(store.records)} 条")
    return store


# ---------------------------------------------------------------- 图片

def extract_image(path: str | Path, log=_log_noop, year_hint: int | None = None) -> tuple[RecordStore, str]:
    from .ocr import ocr_words

    p = Path(path)
    words = ocr_words(p)
    matrix = to_matrix_anchored(words)
    text = "\n".join("".join(w.text for w in line) for line in group_lines(words))
    title = guess_title(text, p.stem)
    # 表名里常写着年份（“各市生产总值（2004年）”），有就用它，没有才用用户填的
    year = infer_year(title) or infer_year(text[:300]) or year_hint
    meta = TableMeta(source=p.name, title=title)
    store = RecordStore()
    store.extend(interpret(matrix, meta, fallback_year=year))
    store.add_block(to_block(matrix, meta, year))
    log(f"  OCR 识别到 {len(words)} 个词，还原出 {len(matrix)} 行表格，抽到 {len(store.records)} 条")
    if not len(store) and matrix:
        log(f"  ! 认出 {len(matrix)} 行表格但没抽到数据：表里没有年份列，"
            f"标题里也没写年份 → 请在「缺省年份」里指定")
    return store, text


# ---------------------------------------------------------------- 调度

def extract_any(path: str | Path, log=_log_noop, pages: list[int] | None = None,
                on_page=None, year_hint: int | None = None,
                ocr_dpi: int = 250, ocr_cache_dir=None) -> tuple[RecordStore, list[str]]:
    """按扩展名选抽取器。返回 (记录库, 提示信息)。"""
    p = Path(path)
    ext = p.suffix.lower()
    notes: list[str] = []
    if ext == ".pdf":
        store, notes = extract_pdf(p, pages=pages, log=log, on_page=on_page,
                                   ocr_dpi=ocr_dpi, ocr_cache_dir=ocr_cache_dir,
                                   year_hint=year_hint)
    elif ext in {".xlsx", ".xlsm", ".xls"}:
        store = extract_excel(p, log=log)
    elif ext in IMAGE_EXT:
        store, _txt = extract_image(p, log=log, year_hint=year_hint)
    elif ext in {".csv"}:
        store = extract_csv(p, log=log)
    elif ext in {".txt", ".md"}:
        store = extract_text(p, log=log)
    else:
        raise ValueError(f"不支持的格式：{ext}（支持 PDF / Excel / CSV / 图片 / 文本）")
    return store, notes


def extract_csv(path: str | Path, log=_log_noop) -> RecordStore:
    p = Path(path)
    store = RecordStore()
    rows: list[list[str]] = []
    for enc in ("utf-8-sig", "gb18030", "utf-8"):
        try:
            with p.open("r", encoding=enc, newline="") as f:
                rows = [[c or "" for c in row] for row in csv.reader(f)]
            break
        except UnicodeDecodeError:
            continue
    rows = [r for r in rows if any(c.strip() for c in r)]
    if rows:
        store.extend(interpret(rows, TableMeta(source=p.name, title=p.stem)))
    return store
