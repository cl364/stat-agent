"""界面背后的「工作台」：文件管理、分析、生成汇总表、导出。

server.py 只管 HTTP；这里管业务，方便脱离界面单独测试。
"""
from __future__ import annotations

import hashlib
import io
import time
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from .fill import FillItem, fill_template
from .normalize import norm_indicator, split_unit
from .records import RecordStore
from .sources import SUPPORTED, extract_any
from .template import TemplateLayout, choose_sheet

TEMPLATE_EXT = {".xlsx", ".xlsm", ".xls"}


def kind_of(p: Path) -> str:
    ext = p.suffix.lower()
    if ext == ".pdf":
        return "pdf"
    if ext in TEMPLATE_EXT:
        return "excel"
    if ext in {".png", ".jpg", ".jpeg", ".bmp", ".webp", ".tif", ".tiff"}:
        return "image"
    return "text"


@dataclass
class FileRef:
    name: str
    path: Path
    kind: str
    role: str = "source"          # template / source
    records: int = 0
    notes: list[str] = field(default_factory=list)
    size: int = 0

    def public(self) -> dict:
        return {
            "name": self.name, "kind": self.kind, "role": self.role,
            "records": self.records, "size": self.size,
            "notes": self.notes[:3],
        }


def _rec_dict(rec) -> dict:
    return {"value": rec.value, "unit": rec.unit or "", "source": rec.source,
            "page": rec.page, "table": rec.table, "raw": rec.raw,
            "label": rec.label()}


def apply_overrides(rows: list[dict], overrides: dict) -> None:
    """把界面上手工改过的格子套回结果（导出走同一条路，保证看到什么就是什么）。"""
    if not overrides:
        return
    for r in rows:
        for c in r["cells"]:
            cid = c.get("id")
            if not cid or cid not in overrides:
                continue
            v = overrides[cid]
            c["value"] = None if v is None else float(v)
            c["manual"] = True
            c["status"] = "manual" if v is not None else "manual_empty"
            c["note"] = "手工填写" if v is not None else "手工留空"


@dataclass
class Cell:
    year: int
    value: float | None
    status: str            # filled / kept / missing / skipped / extra / conflict / manual
    score: float = 0.0
    note: str = ""
    raw: str = ""
    id: str = ""           # "{指标}|{年份}"，界面用来回传手工修改
    candidates: list = field(default_factory=list)   # 同一年份所有来源 [{"value","unit","source","page","table","raw"}]
    manual: bool = False   # 这个值是人手工定的


def _col_year(name: object) -> int | None:
    import re

    m = re.search(r"(?:19|20)\d{2}", str(name))
    return int(m.group(0)) if m else None


def _merge_key(title: object) -> str:
    """同一指标不同年份的表，标题除了年份部分应该一样。"""
    import re

    t = re.sub(r"[（(]?\s*(?:19|20)\d{2}\s*年?(?:底|末)?\s*[)）]?", "", str(title or ""))
    t = re.sub(r"[\s\.\-—_·、，,：:()（）]+", "", t)
    return t


def merge_blocks_by_indicator(blocks: list[dict]) -> tuple[list[dict], list[dict]]:
    """把「同一指标、不同年份」的多张表合成一张（列=年份的并集）。

    只有整张表每一列都是年份时才参与合并 —— 像“财政支出”那种
    列是支出项目的交叉表，原样保留，绝不硬并。
    """
    groups: dict[str, list[tuple[int, dict]]] = {}
    keep: list[int] = []

    for i, b in enumerate(blocks):
        cols = b.get("columns") or []
        years = [_col_year(c.get("name")) for c in cols]
        if not cols or any(y is None for y in years):
            keep.append(i)
            continue
        groups.setdefault(_merge_key(b.get("title")), []).append((i, b))

    out: list[dict] = []
    info: list[dict] = []
    for i in keep:
        out.append(blocks[i])

    for key, items in groups.items():
        if len(items) < 2:
            out.append(items[0][1])
            continue
        items.sort(key=lambda p: min(_col_year(c.get("name")) or 9999
                                     for c in p[1]["columns"]))
        base = items[0][1]
        label_order: list[str] = []
        row_map: dict[str, dict[str, object]] = {}
        year_unit: dict[int, str] = {}
        sources: list[str] = []
        used_years: set[int] = set()

        for _i, b in items:
            src = b.get("source") or ""
            if src and src not in sources:
                sources.append(src)
            for c in b["columns"]:
                y = _col_year(c.get("name"))
                if y is not None and y not in year_unit:
                    year_unit[y] = c.get("unit") or ""
            for r in b["rows"]:
                lb = str(r.get("label") or "").strip()
                if not lb:
                    continue
                if lb not in row_map:
                    row_map[lb] = {}
                    label_order.append(lb)
                for j, c in enumerate(b["columns"]):
                    y = _col_year(c.get("name"))
                    if y is None or y in used_years and lb in row_map[lb] and y in row_map[lb]:
                        continue
                    v = r["values"][j] if j < len(r.get("values") or []) else None
                    if v is not None:
                        row_map[lb][y] = v
            used_years.update(y for y in (_col_year(c.get("name")) for c in b["columns"]) if y)

        years_sorted = sorted(year_unit)
        merged = {
            "title": base.get("title"),
            "year": None,
            "source": " + ".join(sources),
            "page": base.get("page"),
            "merged": True,
            "mergedFrom": [{"title": b.get("title"), "source": b.get("source"),
                            "page": b.get("page")} for _i, b in items],
            "columns": [{"name": str(y), "unit": year_unit.get(y, "")} for y in years_sorted],
            "rows": [{"label": lb,
                      "values": [row_map[lb].get(y) for y in years_sorted]}
                     for lb in label_order],
        }
        out.append(merged)
        info.append({"title": base.get("title"), "years": years_sorted, "sources": sources})

    return out, info


def slice_block(block: dict, rows: list[int] | None = None,
                cols: list[int] | None = None) -> dict:
    """按勾选的行/列裁一块出来。"""
    rs = set(rows) if rows is not None else None
    cs = set(cols) if cols is not None else None
    keep_rows = [r for i, r in enumerate(block["rows"]) if rs is None or i in rs]
    keep_cols = [(i, c) for i, c in enumerate(block["columns"]) if cs is None or i in cs]
    return {
        **{k: v for k, v in block.items() if k not in ("rows", "columns")},
        "columns": [c for _i, c in keep_cols],
        "rows": [
            {"label": r["label"], "values": [r["values"][i] for i, _c in keep_cols]}
            for r in keep_rows
        ],
    }


def build_tables_workbook(blocks: list[dict]) -> bytes:
    """把识别到的表格原样写成工作簿：一张表一个工作表，行=类别，列=指标。"""
    import re

    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, Side
    from openpyxl.utils import get_column_letter

    if not blocks:
        raise ValueError("还没有识别到可导出的表格")

    wb = Workbook()
    wb.remove(wb.active)
    thin = Side(style="thin", color="BFBFBF")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)
    used: set[str] = set()

    for blk in blocks:
        year = blk.get("year")
        base = f"{year} {blk['title']}" if year else str(blk["title"])
        base = re.sub(r"[\\/*\[\]:?]", " ", base).strip()[:28] or "表"
        name, k = base, 2
        while name in used:
            name = f"{base[:26]}_{k}"
            k += 1
        used.add(name)

        ws = wb.create_sheet(name)
        ws.append(["指标"] + [c["name"] for c in blk["columns"]])
        for c in ws[1]:
            c.font = Font(bold=True)
            c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
            c.border = border
        for row in blk["rows"]:
            ws.append([row["label"]] + row["values"])
        for r in ws.iter_rows(min_row=2):
            for c in r:
                c.border = border
                if isinstance(c.value, (int, float)):
                    c.number_format = "#,##0.##"
        ws.column_dimensions["A"].width = 18
        for i in range(len(blk["columns"])):
            ws.column_dimensions[get_column_letter(2 + i)].width = 16
        ws.freeze_panes = "B2"

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


class Workspace:
    def __init__(self, workdir: Path) -> None:
        self.workdir = workdir
        self.workdir.mkdir(parents=True, exist_ok=True)
        self.files: list[FileRef] = []
        self.store = RecordStore()
        self.template_layout: TemplateLayout | None = None
        self.template_error: str = ""
        self.last_analyzed = 0.0
        self.stats: dict = {}
        self.merge_years = True   # 跨年份合并同一指标（默认自动开）
        self._cache: dict[str, tuple[list, list]] = {}   # 抽取结果缓存：没变过的文件不再重读

    # ------------------------------------------------ 文件

    def find(self, name: str) -> FileRef | None:
        for f in self.files:
            if f.name == name:
                return f
        return None

    def add(self, src: Path, name: str | None = None, role: str | None = None) -> FileRef:
        name = name or src.name
        existing = self.find(name)
        if existing:
            # 同名文件重新上传：只从列表里去掉旧记录，绝对不碰磁盘 ——
            # 新上传的正是同一个路径，一删/一挪就把刚写好的文件弄没了。
            self.files.remove(existing)
        ext = src.suffix.lower()
        if ext not in SUPPORTED:
            raise ValueError(f"不支持的格式：{ext}")
        if role == "template":
            if ext not in TEMPLATE_EXT:
                raise ValueError("目标表只能是 Excel（.xlsx/.xlsm/.xls）")
            for other in self.files:
                other.role = "source"
        elif not role:
            role = "template" if (ext in TEMPLATE_EXT and not self.template_files()) else "source"
        ref = FileRef(name=name, path=src, kind=kind_of(src), role=role, size=src.stat().st_size)
        self.files.append(ref)
        return ref

    def template_files(self) -> list[FileRef]:
        return [f for f in self.files if f.role == "template"]

    def source_files(self) -> list[FileRef]:
        return [f for f in self.files if f.role == "source"]

    def set_role(self, name: str, role: str) -> None:
        ref = self.find(name)
        if not ref:
            return
        if role == "template":
            if ref.kind != "excel":
                raise ValueError("只有 Excel 能当目标表")
            for other in self.files:
                if other is not ref and other.role == "template":
                    other.role = "source"
        ref.role = role
        self.read_template()   # 换目标表只重读那张 Excel，不动数据源

    def remove(self, name: str) -> None:
        ref = self.find(name)
        if not ref:
            return
        self.files.remove(ref)
        # 记录库 / 表格块里属于这个文件的，直接摘掉 —— 不用重跑 OCR
        def belongs(src: str) -> bool:
            return src == name or src.startswith(name + "#")

        self.store.records = [r for r in self.store.records if not belongs(r.source)]
        self.store.blocks = [b for b in self.store.blocks if not belongs(b.get("source") or "")]
        for k in [k for k in self._cache if k.startswith(name + "|")]:
            self._cache.pop(k, None)
        if ref.role == "template":
            self.read_template()
        # 不真删用户的文件，挪到 work/_trash 里（曾经因为这个把人的年鉴删了）
        try:
            if ref.path.exists() and ref.path.parent == self.workdir:
                trash = self.workdir.parent / "_trash"
                trash.mkdir(parents=True, exist_ok=True)
                target = trash / ref.path.name
                k = 1
                while target.exists():
                    target = trash / f"{ref.path.stem}_{k}{ref.path.suffix}"
                    k += 1
                ref.path.rename(target)
        except OSError:
            pass

    def clear(self, role: str | None = None) -> int:
        """role=None 全清；role='source' 只清数据源，目标表保留。"""
        targets = [f for f in self.files if role is None or f.role == role]
        for f in targets:
            self.remove(f.name)
        self.store = RecordStore()
        self.stats = {}
        if role is None:
            self.template_layout = None
            self.template_error = ""
        return len(targets)

    def restore(self) -> int:
        """服务重启后，把 uploads 目录里还在的文件重新挂回会话，用户不用重拖。"""
        if not self.workdir.is_dir():
            return 0
        n = 0
        for p in sorted(self.workdir.iterdir()):
            if not p.is_file() or p.suffix.lower() not in SUPPORTED:
                continue
            if self.find(p.name):
                continue
            try:
                self.add(p, name=p.name)
                n += 1
            except Exception:
                continue
        return n

    # ------------------------------------------------ 分析

    def read_template(self) -> None:
        """只重读目标表（很快），不碰数据源。"""
        self.template_layout = None
        self.template_error = ""
        tpl = self.template_files()
        if not tpl:
            return
        try:
            _wb, layout = choose_sheet(tpl[0].path)
            self.template_layout = layout
        except Exception as e:  # noqa: BLE001
            self.template_error = f"{type(e).__name__}: {e}"

    @staticmethod
    def _cache_key(ref, pages, year_hint, ocr_dpi) -> str:
        try:
            st = ref.path.stat()
            stamp = f"{st.st_size}_{int(st.st_mtime)}"
        except OSError:
            stamp = "0_0"
        pg = ",".join(str(p) for p in pages) if pages else "all"
        return f"{ref.name}|{stamp}|{pg}|{year_hint}|{ocr_dpi}"

    # 抽取结果落盘，重启后第一次分析也不用重跑 OCR。
    # 改了抽取逻辑就把 EXTRACT_VERSION 加一，旧缓存自动失效。
    EXTRACT_VERSION = 3

    def _cache_file(self, key: str):
        import hashlib

        h = hashlib.sha1(f"v{self.EXTRACT_VERSION}|{key}".encode()).hexdigest()[:20]
        return self.workdir.parent / "extract_cache" / f"{h}.pkl"

    def _load_disk_cache(self, key: str):
        import pickle

        p = self._cache_file(key)
        if not p.is_file():
            return None
        try:
            with p.open("rb") as f:
                return pickle.load(f)
        except Exception:  # noqa: BLE001
            return None

    def _save_disk_cache(self, key: str, value) -> None:
        import pickle

        p = self._cache_file(key)
        try:
            p.parent.mkdir(parents=True, exist_ok=True)
            tmp = p.with_suffix(".tmp")
            with tmp.open("wb") as f:
                pickle.dump(value, f, protocol=4)
            tmp.replace(p)
        except Exception:  # noqa: BLE001
            pass

    def reanalyze_sources(self, progress=None, pages: list[int] | None = None,
                          year_hint: int | None = None, ocr_dpi: int = 250) -> None:
        """只重抽数据源、不动目标表（删文件/换角色后用这个，快）。"""
        self.analyze(progress=progress, pages=pages, year_hint=year_hint, ocr_dpi=ocr_dpi)

    def analyze(self, progress=None, pages: list[int] | None = None,
                year_hint: int | None = None, ocr_dpi: int = 250) -> None:
        """把所有「数据源」重新抽一遍，顺便读懂目标表。

        每个文件的结果按（名字+大小+修改时间+参数）缓存：没变过的文件直接复用，
        所以「换个目标表」「删掉一个数据源」都不会再 OCR 一遍。
        """
        sources = self.source_files()
        store = RecordStore()
        total = max(1, len(sources))
        scan_pages = sum(1 for f in sources if f.kind == "pdf")
        reused = 0
        for idx, ref in enumerate(sources):
            def _page(page_no: int, page_total: int, idx=idx, ref=ref) -> None:
                if progress:
                    base = idx / total
                    progress(min(0.99, base + (page_no / max(1, page_total)) / total),
                             f"{ref.name}  第 {page_no}/{page_total} 页")

            key = self._cache_key(ref, pages, year_hint, ocr_dpi)
            hit = self._cache.get(key)
            if hit is None:
                hit = self._load_disk_cache(key)
                if hit is not None:
                    self._cache[key] = hit
            if hit is not None:
                recs, blocks = hit
                ref.records = len(recs)
                store.extend(recs)
                store.blocks.extend(blocks)
                reused += 1
                if progress:
                    progress((idx + 1) / total, f"{ref.name} 已缓存，跳过")
                continue

            if progress:
                progress(idx / total, f"正在读取 {ref.name}")
            try:
                sub, notes = extract_any(ref.path, log=lambda m: None,
                                         pages=pages,
                                         on_page=_page if ref.kind == "pdf" else None,
                                         year_hint=year_hint,
                                         ocr_dpi=ocr_dpi,
                                         ocr_cache_dir=self.workdir.parent / "ocr_cache")
                ref.records = len(sub.records)
                ref.notes = notes
                blocks = list(getattr(sub, "blocks", []))
                store.extend(sub.records)
                store.blocks.extend(blocks)
                self._cache[key] = (list(sub.records), blocks)
                self._save_disk_cache(key, (list(sub.records), blocks))
            except Exception as e:  # noqa: BLE001
                ref.records = 0
                ref.notes = [f"读取失败：{type(e).__name__}: {e}"]

        self.store = store
        self.read_template()

        self.last_analyzed = time.time()
        self.stats = {
            "records": len(store),
            "indicators": len({r.key for r in store.records}),
            "sources": len(sources),
            "scanned": scan_pages,
        }
        if progress:
            progress(1.0, "完成")

    # ------------------------------------------------ 快照（给前端渲染右侧清单）

    def tables(self) -> list[dict]:
        """界面上看到的那份表格清单（跨年合并后）。"""
        if self.merge_years:
            return merge_blocks_by_indicator(self.store.blocks)[0]
        return self.store.blocks

    def snapshot(self) -> dict:
        years_all = sorted({r.year for r in self.store.records})
        by_key: dict[str, list] = {}
        for r in self.store.records:
            by_key.setdefault(r.key, []).append(r)

        # 目标表的每一行 → 最匹配的指标
        row_match: dict[int, dict] = {}
        key_to_row: dict[str, dict] = {}
        if self.template_layout:
            for row, label in sorted(self.template_layout.indicator_rows.items()):
                cands = self.store.candidates(label, min_score=60.0)
                best = cands[0] if cands else (0.0, "")
                row_match[row] = {"row": row, "label": label,
                                  "key": best[1], "score": round(best[0], 1)}
                if best[1] and best[0] >= 70:
                    key_to_row.setdefault(best[1], row_match[row])

        indicators = []
        for key, recs in by_key.items():
            years = sorted({r.year for r in recs})
            sample = recs[0]
            srcs = sorted({f"{r.source}" + (f" p{r.page}" if r.page else "") for r in recs})[:4]
            disp = Counter(r.indicator for r in recs).most_common(1)[0][0]
            match = key_to_row.get(key)
            indicators.append({
                "key": key,
                "name": disp,
                "unit": sample.unit or "",
                "years": years,
                "count": len(recs),
                "sources": srcs,
                "tables": sorted({r.table for r in recs if r.table})[:2],
                "matchRow": match["row"] if match else None,
                "matchScore": match["score"] if match else 0,
            })
        indicators.sort(key=lambda d: (d["matchRow"] is None, d["matchRow"] or 0,
                                       -len(d["years"]), d["name"]))

        template = None
        if self.template_layout:
            lay = self.template_layout
            template = {
                "sheet": lay.sheet,
                "orientation": lay.orientation,
                "years": lay.years,
                "rows": [{"row": r, "label": lb} for r, lb in sorted(lay.indicator_rows.items())],
                "matches": [row_match[r] for r in sorted(row_match)],
                "describe": lay.describe(),
            }

        blocks = self.store.blocks
        if self.merge_years:
            tables, merge_groups = merge_blocks_by_indicator(blocks)
        else:
            tables, merge_groups = blocks, []

        return {
            "files": [self._file_public(f) for f in self.files],
            "template": template,
            "templateError": self.template_error,
            "indicators": indicators,
            "tables": tables,
            "merge": {"enabled": bool(self.merge_years), "groups": merge_groups,
                      "before": len(blocks), "after": len(tables)},
            "years": years_all,
            "stats": self.stats,
        }

    def _file_public(self, f: "FileRef") -> dict:
        """每个文件抽到多少条，按记录库现算 —— 重传同名文件也不会显示成 0。"""
        n = sum(1 for r in self.store.records
                if r.source == f.name or r.source.startswith(f.name + "#"))
        f.records = n
        return f.public()

    # ------------------------------------------------ 生成汇总表

    def _decorate(self, rows: list[dict], min_score: float) -> None:
        """给每个格子补上：稳定 id（供界面回传手工值）+ 同年份的全部来源候选。"""
        for r in rows:
            name = r.get("matched") or split_unit(r["label"])[0]
            for c in r["cells"]:
                c["id"] = f"{r['label']}|{c['year']}"
                m = self.store.resolve(name, c["year"], min_score=min_score)
                cands = []
                if m.record is not None:
                    cands.append(_rec_dict(m.record))
                cands.extend(_rec_dict(a) for a in m.alternatives)
                c["candidates"] = cands

    def build(self, keys: list[str] | None = None, year_range: list[int] | None = None,
              min_score: float = 85.0, overrides: dict | None = None) -> dict:
        keyset = set(keys or [])
        lo, hi = (year_range[0], year_range[1]) if year_range else (None, None)

        def in_range(y: int) -> bool:
            return (lo is None or y >= lo) and (hi is None or y <= hi)

        lay = self.template_layout
        rows: list[dict] = []
        if lay is not None:
            years = [y for y in lay.years if in_range(y)]
            _wb, lay = choose_sheet(self.template_files()[0].path)
            if lay.orientation == "years_cols":
                lay.year_cols = {c: y for c, y in lay.year_cols.items() if in_range(y)}
            else:
                lay.year_rows = {r: y for r, y in lay.year_rows.items() if in_range(y)}
            result = fill_template(_wb, lay, self.store, min_score=min_score,
                                   allowed_keys=keyset, convert_units=True)

            by_row: dict[int, list[FillItem]] = {}
            for item in result.items:
                # 纵表按行号归组；横表指标在列上，按列号归组
                gk = item.row if lay.orientation == "years_cols" else item.col
                by_row.setdefault(gk, []).append(item)
            for row in sorted(lay.indicator_rows):
                items = by_row.get(row, [])
                if not items:
                    continue
                label = lay.indicator_rows[row]
                _name, unit = split_unit(label)
                best = max(items, key=lambda x: x.score)
                cells = [Cell(i.year, i.value, i.status, i.score, i.note) for i in
                         sorted(items, key=lambda x: x.year)]
                rows.append({
                    "label": label, "unit": unit or "", "row": row, "kind": "template",
                    "matched": best.matched, "score": round(best.score, 1),
                    "cells": [c.__dict__ for c in cells],
                })

        # 勾选了、但目标表里没有对应行的指标 → 追加“附加”行（导出时进单独工作表）
        for extra in self._extra_rows(keyset - self.matched_template_keys(), lo, hi,
                                      min_score) if lay is not None else []:
            cells = [Cell(c["year"], c["value"], "extra", 100.0, "不在目标表里").__dict__
                     for c in extra["cells"]]
            rows.append({"label": f"{extra['matched']}（{extra['unit']}）" if extra["unit"] else extra["matched"],
                         "unit": extra["unit"], "row": None, "kind": "extra",
                         "matched": extra["matched"], "score": 100.0, "cells": cells})

        # 没有目标表：直接用勾选的指标建一张新表
        if lay is None:
            for key in sorted(keyset):
                recs = [r for r in self.store.records if r.key == key and in_range(r.year)]
                if not recs:
                    continue
                name = recs[0].indicator
                unit = recs[0].unit or ""
                cells = []
                for y in sorted({r.year for r in recs}):
                    m = self.store.resolve(name, y, min_score=min_score)
                    if m.record is None:
                        low_m = self.store.resolve(name, y, min_score=max(60.0, min_score - 25))
                        cells.append(Cell(y, low_m.value, "missing", low_m.score,
                                          "候选低于阈值" if low_m.record else "").__dict__)
                    else:
                        note = m.conflict_note() or (f"来源 {m.record.source}"
                                                     + (f" p{m.record.page}" if m.record.page else ""))
                        cells.append(Cell(y, m.record.value, "conflict" if m.conflict else "filled",
                                          m.score, note).__dict__)
                rows.append({"label": f"{name}（{unit}）" if unit else name, "unit": unit,
                             "row": None, "kind": "new", "matched": name,
                             "score": 100.0, "cells": cells})

        all_years = sorted({c["year"] for r in rows for c in r["cells"]})
        self._decorate(rows, min_score)
        apply_overrides(rows, overrides or {})
        summary = {"rows": len(rows), "years": len(all_years),
                   "filled": sum(1 for r in rows for c in r["cells"]
                                 if c["status"] in ("filled", "converted", "extra", "manual")),
                   "kept": sum(1 for r in rows for c in r["cells"] if c["status"] == "kept"),
                   "missing": sum(1 for r in rows for c in r["cells"] if c["status"] == "missing"),
                   "conflict": sum(1 for r in rows for c in r["cells"] if c["status"] == "conflict"),
                   "manual": sum(1 for r in rows for c in r["cells"] if c["manual"]),
                   "skipped": sum(1 for r in rows for c in r["cells"] if c["status"] == "skipped")}
        return {"rows": rows, "years": all_years, "summary": summary,
                "template": lay.describe() if lay else None}

    # ------------------------------------------------ 导出

    def export_tables(self, indices: list[int] | None = None,
                      rows: list[int] | None = None,
                      cols: list[int] | None = None) -> tuple[bytes, str]:
        """把识别到的表原样导出：一张表一个工作表，行=类别，列=指标。"""
        blocks = self.tables()
        if indices:
            keep = set(indices)
            blocks = [b for i, b in enumerate(blocks) if i in keep]
        blocks = [slice_block(b, rows, cols) for b in blocks]
        blob = build_tables_workbook(blocks)
        return blob, f"还原表格_{time.strftime('%Y%m%d_%H%M')}.xlsx"

    def write_block_into_template(self, table_idx: int, rows: list[int] | None = None,
                                  cols: list[int] | None = None, sheet: str | None = None,
                                  cell: str = "A1", header: bool = True) -> tuple[bytes, str]:
        """把选中的数据直接写进用户上传的目标 Excel（保留它原来的内容）。"""
        from openpyxl import load_workbook
        from openpyxl.styles import Font
        from openpyxl.utils import coordinate_to_tuple, get_column_letter

        tpl = self.template_files()
        if not tpl:
            raise ValueError("还没有目标表：先把要写入的 Excel 拖进左边")
        blocks = self.tables()
        if not (0 <= table_idx < len(blocks)):
            raise ValueError("找不到这张表")
        blk = slice_block(blocks[table_idx], rows, cols)

        wb = load_workbook(tpl[0].path)
        ws = wb[sheet] if sheet and sheet in wb.sheetnames else wb[wb.sheetnames[0]]
        r0, c0 = coordinate_to_tuple(cell)

        if header:
            ws.cell(row=r0, column=c0, value="指标").font = Font(bold=True)
            for j, col in enumerate(blk["columns"]):
                c = ws.cell(row=r0, column=c0 + 1 + j,
                            value=f"{col['name']}（{col['unit']}）" if col["unit"] else col["name"])
                c.font = Font(bold=True)
            r0 += 1

        for i, row in enumerate(blk["rows"]):
            ws.cell(row=r0 + i, column=c0, value=row["label"])
            for j, v in enumerate(row["values"]):
                if v is not None:
                    ws.cell(row=r0 + i, column=c0 + 1 + j, value=v)
        for j in range(len(blk["columns"])):
            ws.column_dimensions[get_column_letter(c0 + 1 + j)].width = 15

        buf = io.BytesIO()
        wb.save(buf)
        return buf.getvalue(), f"{tpl[0].path.stem}_已写入_{time.strftime('%H%M%S')}.xlsx"

    # ------------------------------------------------ 查看数据源 / 目标表

    def source_page_png(self, name: str, page: int = 1) -> bytes:
        """把来源文件的某一页渲染成 PNG：图片直接给原图，PDF 渲染第 page 页。"""
        ref = self.find(name)
        if ref is None:
            raise ValueError(f"没有这个文件：{name}")
        if ref.kind == "image":
            return ref.path.read_bytes()
        if ref.kind != "pdf":
            raise ValueError("只有 PDF 和图片能看原图")

        cache = self.workdir.parent / "render"
        cache.mkdir(parents=True, exist_ok=True)
        st = ref.path.stat()
        key = f"{ref.name}_{st.st_size}_{int(st.st_mtime)}_{page}"
        out = cache / (hashlib.sha1(key.encode()).hexdigest()[:16] + ".png")
        if out.exists():
            return out.read_bytes()

        import pypdfium2 as pdfium

        pdf = pdfium.PdfDocument(str(ref.path))
        try:
            idx = max(0, min(page - 1, len(pdf) - 1))
            pil = pdf[idx].render(scale=150 / 72).to_pil()
            buf = io.BytesIO()
            pil.save(buf, format="PNG")
            data = buf.getvalue()
        finally:
            pdf.close()
        out.write_bytes(data)
        return data

    def template_preview(self, max_rows: int = 40, max_cols: int = 14) -> dict:
        """目标表预览：工作表列表 + 每张表前几十行。"""
        from openpyxl import load_workbook

        tpl = self.template_files()
        if not tpl:
            return {"ok": False, "error": "还没有目标表：先把要写入的 Excel 拖进左边"}
        wb = load_workbook(tpl[0].path, data_only=True)
        sheets = []
        for ws in wb.worksheets:
            rows = []
            for row in ws.iter_rows(min_row=1, max_row=min(ws.max_row, max_rows),
                                    max_col=min(ws.max_column, max_cols),
                                    values_only=True):
                rows.append(["" if v is None else v for v in row])
            sheets.append({
                "name": ws.title,
                "rows": rows,
                "maxRow": ws.max_row,
                "maxCol": ws.max_column,
                "truncated": ws.max_row > max_rows or ws.max_column > max_cols,
            })
        return {"ok": True, "file": tpl[0].name, "sheets": sheets,
                "active": self.template_layout.sheet if self.template_layout else sheets[0]["name"]}

    def _write_one(self, wb, blk: dict, sheet: str, overwrite: bool,
                   year_override: int | None = None,
                   col_index: int | None = None) -> dict:
        """把一张表按「城市名对行、年份对列」写进 wb 的某张工作表。

        适合这种模板：第 4 行是 `地级市 | 序 | 2004 | 2005 …`，下面一行一个市。
        ``year_override`` 指定写进哪一年（表里没有年份列时用）；
        ``col_index`` 指定用表里的第几列（8 列的交叉表要挑一列写进单年表）。
        """
        from difflib import SequenceMatcher

        from .normalize import norm_text, parse_year

        if sheet not in wb.sheetnames:
            raise ValueError(f"工作簿里没有工作表「{sheet}」")
        ws = wb[sheet]
        max_r, max_c = ws.max_row, ws.max_column

        # 1) 找年份表头行：哪一行的年份最多
        best_row, best_years = None, {}
        for r in range(1, min(max_r, 40) + 1):
            years = {}
            for c in range(1, min(max_c, 60) + 1):
                y = parse_year(ws.cell(row=r, column=c).value)
                if y:
                    years[c] = y
            if len(years) > len(best_years):
                best_row, best_years = r, years
        if not best_years:
            raise ValueError("这张表里找不到「年份」表头行，换一张表或改用整块粘贴")

        # 2) 标签列：年份列左边、文字最多的那一列
        first_year_c = min(best_years)
        label_col, best_hits = first_year_c - 1, -1
        for c in range(1, first_year_c):
            hits = sum(1 for r in range(best_row + 1, max_r + 1)
                       if ws.cell(row=r, column=c).value not in (None, ""))
            if hits > best_hits:
                label_col, best_hits = c, hits
        if not label_col or best_hits <= 0:
            raise ValueError("这张表里找不到城市/指标列")

        # 3) 行索引：城市名 → 行号（郑州 与 郑州市、济源市 与 济源示范区 要能对上）
        import re as _re

        def _core(s: object) -> str:
            t = norm_text(s)
            return _re.sub(r"(市|地区|示范区|自治州|盟|县|区)$", "", t)

        targets: dict[str, int] = {}
        cores: dict[str, int] = {}
        for r in range(best_row + 1, max_r + 1):
            v = ws.cell(row=r, column=label_col).value
            if v in (None, ""):
                continue
            targets[norm_text(v)] = r
            cores.setdefault(_core(v), r)

        matched_rows, unmatched = [], []
        for row in blk["rows"]:
            key = norm_text(row["label"])
            kc = _core(row["label"])
            r = targets.get(key) or cores.get(kc)
            if r is None:
                best, best_s = None, 0.0
                for k, cand in targets.items():
                    s = SequenceMatcher(None, kc, _core(k)).ratio()
                    if s > best_s:
                        best, best_s = cand, s
                r = best if best_s >= 0.8 else None
            (matched_rows.append((row, r)) if r else unmatched.append(row["label"]))

        # 4) 写：只填空格（除非 overwrite）
        written = kept = 0
        used_years, lost_years = [], []
        year_col_of = {yy: cc for cc, yy in best_years.items()}

        # 指定了年份（表里没有年份列时）就整表往那一列写；
        # 否则按列名里的年份对齐。列号 col_index 决定用表里的第几列。
        if year_override:
            ncol = max(1, len(blk["columns"]))
            j = 0 if col_index is None else max(0, min(int(col_index), ncol - 1))
            plan = [(int(year_override), j)]
            if int(year_override) not in year_col_of:
                lost_years.append(str(year_override))
        else:
            plan = []
            for j, col in enumerate(blk["columns"]):
                yr = parse_year(col["name"])
                if not yr or yr not in year_col_of:
                    lost_years.append(col["name"])
                elif yr:
                    plan.append((yr, j))

        for row, r in matched_rows:
            for yr, j in plan:
                c = year_col_of.get(yr)
                if c is None:
                    continue
                v = row["values"][j] if j < len(row.get("values") or []) else None
                if v is None:
                    continue
                cell = ws.cell(row=r, column=c)
                if cell.value not in (None, "") and not overwrite:
                    kept += 1
                    continue
                cell.value = v
                written += 1
                if yr not in used_years:
                    used_years.append(yr)

        has_year_cols = any(parse_year(c["name"]) for c in blk["columns"])
        report = {
            "written": written, "kept": kept,
            "unmatched": unmatched,
            "yearsUsed": sorted(used_years),
            "yearsNotInTemplate": lost_years,
            "yearOverride": year_override,
            "sourceYears": [y for y in (parse_year(c["name"]) for c in blk["columns"]) if y],
            "headerRow": best_row, "labelColumn": label_col,
            "sheet": sheet,
            "reason": self._why_zero(written, kept, lost_years, unmatched,
                                    year_override, bool(plan), has_year_cols),
        }
        return report

    @staticmethod
    def _why_zero(written: int, kept: int, lost: list[str], unmatched: list[str],
                  year_override, has_plan: bool, has_year_cols: bool = True) -> str:
        """给「写了 0 格」一个能看懂的原因。"""
        if written:
            return ""
        if not has_plan:
            if year_override:
                return f"目标表里没有 {year_override} 年这一列"
            if has_year_cols and lost:
                return f"目标表里没有这几年的列：{'/'.join(lost[:4])}；可在「年份」里手动指定"
            return "这张表的列不是年份，请在「年份」里指定写进哪一年"
        if kept:
            return f"{kept} 格目标表里已经有数了；要覆盖请勾「覆盖已有数值」"
        if unmatched:
            return f"城市名对不上（{len(unmatched)} 行）"
        return "没有可写的数值"

    def write_block_smart(self, table_idx: int, sheet: str,
                          rows: list[int] | None = None,
                          cols: list[int] | None = None,
                          overwrite: bool = False,
                          year: int | None = None,
                          col: int | None = None) -> tuple[bytes, str, dict]:
        """一张表写进一个工作表。"""
        from openpyxl import load_workbook

        tpl = self.template_files()
        if not tpl:
            raise ValueError("还没有目标表：先把要写入的 Excel 拖进左边")
        blocks = self.tables()
        if not (0 <= table_idx < len(blocks)):
            raise ValueError("找不到这张表")
        blk = slice_block(blocks[table_idx], rows, cols)

        wb = load_workbook(tpl[0].path)
        report = self._write_one(wb, blk, sheet, overwrite, year_override=year, col_index=col)
        buf = io.BytesIO()
        wb.save(buf)
        name = f"{tpl[0].path.stem}_{sheet}_{time.strftime('%H%M%S')}.xlsx"
        return buf.getvalue(), name, report

    def write_blocks_batch(self, items: list[dict], overwrite: bool = False,
                           dry: bool = False) -> tuple[bytes, str, dict]:
        """多张表 → 同一个工作簿的不同工作表，只下载一次。"""
        from openpyxl import load_workbook

        tpl = self.template_files()
        if not tpl:
            raise ValueError("还没有目标表：先把要写入的 Excel 拖进左边")
        if not items:
            raise ValueError("没有要写入的表")

        blocks = self.tables()
        wb = load_workbook(tpl[0].path)
        reports, errors = [], []
        for it in items:
            try:
                idx = int(it.get("tableIdx"))
            except (TypeError, ValueError):
                continue
            if not (0 <= idx < len(blocks)):
                continue
            blk = slice_block(blocks[idx], it.get("rows"), it.get("cols"))
            sheet = (it.get("sheet") or "").strip()
            yr = it.get("year")
            try:
                yr = int(yr) if yr not in (None, "", "null") else None
            except (TypeError, ValueError):
                yr = None
            cl = it.get("col")
            try:
                cl = int(cl) if cl not in (None, "", "null") else None
            except (TypeError, ValueError):
                cl = None
            try:
                rep = self._write_one(wb, blk, sheet, overwrite, year_override=yr, col_index=cl)
                rep["title"] = blk["title"]
                rep["year"] = blk.get("year")
                reports.append(rep)
            except Exception as e:  # noqa: BLE001
                errors.append({"title": blk["title"], "sheet": sheet, "error": str(e)})

        buf = io.BytesIO()
        if not dry:
            wb.save(buf)
        summary = {
            "sheets": len(reports),
            "written": sum(r["written"] for r in reports),
            "kept": sum(r["kept"] for r in reports),
            "dry": bool(dry),
            "details": reports,
            "errors": errors,
        }
        name = f"{tpl[0].path.stem}_批量写入_{time.strftime('%H%M%S')}.xlsx"
        return buf.getvalue(), name, summary

    def matched_template_keys(self) -> set[str]:
        """目标表每一行实际对应到了记录库里的哪个指标。"""
        lay = self.template_layout
        if lay is None:
            return set()
        out: set[str] = set()
        for label in lay.indicator_rows.values():
            cands = self.store.candidates(label, min_score=70.0)
            if cands:
                out.add(cands[0][1])
        return out

    def export(self, keys: list[str] | None = None, year_range: list[int] | None = None,
               min_score: float = 85.0, overrides: dict | None = None) -> tuple[bytes, str]:
        """按当前界面看到的样子落盘：自动值 + 人手改过的值。"""
        from openpyxl import Workbook
        from openpyxl.styles import Font

        keyset = set(keys or [])
        lo, hi = (year_range[0], year_range[1]) if year_range else (None, None)
        data = self.build(keys, year_range, min_score, overrides)
        rows = data["rows"]
        stamp = time.strftime("%Y%m%d_%H%M")
        lay = self.template_layout

        if lay is not None:
            wb, lay = choose_sheet(self.template_files()[0].path)
            if lay.orientation == "years_cols":
                lay.year_cols = {c: y for c, y in lay.year_cols.items()
                                 if (lo is None or y >= lo) and (hi is None or y <= hi)}
            else:
                lay.year_rows = {r: y for r, y in lay.year_rows.items()
                                 if (lo is None or y >= lo) and (hi is None or y <= hi)}
            fill_template(wb, lay, self.store, min_score=min_score, allowed_keys=keyset)
            self._patch_manual(wb, lay, rows)
            fname = f"{self.template_files()[0].path.stem}_已填_{stamp}.xlsx"
        else:
            wb = Workbook()
            fname = f"汇总表_{stamp}.xlsx"

        extra = [r for r in rows if r["kind"] in ("extra", "new")]
        if extra:
            title = "附加指标" if lay is not None else "汇总"
            ws = wb.create_sheet(title) if lay is not None else wb.active
            if lay is None:
                ws.title = title
            ws.append(["指标", "单位"] + [str(c["year"]) for c in extra[0]["cells"]])
            for c in ws[1]:
                c.font = Font(bold=True)
            for r in extra:
                ws.append([r["matched"], r["unit"]] + [c["value"] for c in r["cells"]])
            ws.column_dimensions["A"].width = 32

        buf = io.BytesIO()
        wb.save(buf)
        return buf.getvalue(), fname

    def _patch_manual(self, wb, lay: TemplateLayout, rows: list[dict]) -> None:
        """把界面上手工改过的格子写进工作簿（自动填充已经写过的会被覆盖）。"""
        if not rows:
            return
        ws = wb[lay.sheet]
        if lay.orientation == "years_cols":
            year_pos = {y: c for c, y in lay.year_cols.items()}
            for r in rows:
                if r["kind"] != "template":
                    continue
                for c in r["cells"]:
                    if not c["manual"]:
                        continue
                    col = year_pos.get(c["year"])
                    if col:
                        ws.cell(row=r["row"], column=col).value = c["value"]
        else:
            year_pos = {y: rr for rr, y in lay.year_rows.items()}
            # 横表：指标在表头（列），年份在行
            for r in rows:
                if r["kind"] != "template":
                    continue
                col = r["row"]
                for c in r["cells"]:
                    if c["manual"] and c["year"] in year_pos:
                        ws.cell(row=year_pos[c["year"]], column=col).value = c["value"]

    def _write_flat(self, wb, keyset, lo, hi, min_score) -> None:
        from openpyxl.styles import Font

        ws = wb.active
        ws.title = "汇总"
        years = sorted({r.year for r in self.store.records
                        if (not keyset or r.key in keyset)
                        and (lo is None or r.year >= lo) and (hi is None or r.year <= hi)})
        ws.append(["指标"] + years)
        for c in ws[1]:
            c.font = Font(bold=True)
        for key in sorted(keyset):
            recs = [r for r in self.store.records if r.key == key]
            if not recs:
                continue
            name = recs[0].indicator
            ws.append([name] + [next((r.value for r in recs if r.year == y), None) for y in years])
        ws.column_dimensions["A"].width = 32

    def _extra_rows(self, keyset, lo, hi, min_score) -> list[dict]:
        """勾选了、但目标表里没有对应行的指标。"""
        if not keyset:
            return []
        out = []
        for key in sorted(keyset):
            recs = [r for r in self.store.records if r.key == key]
            if not recs:
                continue
            ys = sorted({r.year for r in recs
                         if (lo is None or r.year >= lo) and (hi is None or r.year <= hi)})
            if not ys:
                continue
            cells = []
            for y in ys:
                rec = next((r for r in recs if r.year == y), None)
                cells.append({"year": y, "value": rec.value if rec else None,
                              "unit": recs[0].unit or ""})
            out.append({"matched": recs[0].indicator, "unit": recs[0].unit or "", "cells": cells})
        return out
