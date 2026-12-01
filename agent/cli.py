"""命令行入口。

  python -m agent info
  python -m agent extract -s 河南统计年鉴2024.pdf
  python -m agent fill -t 目标表.xlsx -s 河南统计年鉴2024.pdf -y 2015-2023
  python -m agent ocr -i 照片.jpg -o 识别文本.txt
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

from . import __version__

OUT_DIR_DEFAULT = "out"
INPUT_DIR = "input"


def _utf8_stdout() -> None:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
        except Exception:
            pass


def _parse_years(text: str | None) -> tuple[int, int] | None:
    if not text:
        return None
    t = text.replace("－", "-").replace("—", "-").replace("~", "-").replace("至", "-")
    if "-" in t:
        lo, hi = t.split("-", 1)
        return int(lo), int(hi)
    y = int(t)
    return y, y


def _stamp() -> str:
    return time.strftime("%Y%m%d_%H%M")


def cmd_info(args) -> int:
    print(f"stat-agent {__version__}")
    print(f"Python {sys.version.split()[0]}  ({sys.executable})")
    checks = [
        ("pdfplumber", "PDF 解析"),
        ("pypdfium2", "扫描页渲染"),
        ("openpyxl", "Excel 读写"),
        ("rapidfuzz", "指标名模糊匹配"),
        ("numpy", "图像分析"),
        ("rapidocr_onnxruntime", "OCR 主后端"),
        ("PIL", "图片预处理"),
    ]
    for mod, why in checks:
        try:
            __import__(mod)
            print(f"  [OK]   {mod:<12} {why}")
        except Exception:
            print(f"  [缺失] {mod:<12} {why}")
    from .ocr import ocr_available
    ok, info = ocr_available()
    print(f"  图片 OCR：{'可用' if ok else '不可用'}（{info}）")
    return 0


def cmd_ocr(args) -> int:
    from .ocr import ocr_text
    text = ocr_text(args.image)
    out = Path(args.out) if args.out else Path(OUT_DIR_DEFAULT) / (Path(args.image).stem + "_ocr.txt")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text, encoding="utf-8")
    print(f"识别完成 → {out}（{len(text)} 字）")
    print("-" * 60)
    print(text[:2000])
    return 0


def _year_arg(args) -> int | None:
    """--year：给“整表只有一年数据（截面表）”兜底。"""
    v = getattr(args, "year", None)
    if not v:
        return None
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def _parse_pages(text: str | None) -> list[int] | None:
    """'1-20,35,40-50' → [1..20,35,40..50]"""
    if not text:
        return None
    out: set[int] = set()
    for part in text.replace("，", ",").split(","):
        part = part.strip().replace("－", "-").replace("—", "-")
        if not part:
            continue
        if "-" in part:
            lo, hi = part.split("-", 1)
            out.update(range(int(lo), int(hi) + 1))
        else:
            out.add(int(part))
    return sorted(out)


def _discover_inputs() -> list[str]:
    """没写 -s 时，自动用 input/ 里所有支持的文件。"""
    from .sources import SUPPORTED

    d = Path(INPUT_DIR)
    if not d.is_dir():
        return []
    skip_prefix = ("~$", "_", "说明", "readme", "README")
    files = sorted(
        p for p in d.iterdir()
        if p.is_file()
        and p.suffix.lower() in SUPPORTED
        and not p.name.startswith(skip_prefix)
        and "说明" not in p.name
    )
    return [str(p) for p in files]


def _resolve_sources(explicit: list[str] | None, exclude: Path | None = None) -> list[str]:
    srcs = list(explicit or [])
    if not srcs:
        found = _discover_inputs()
        if exclude is not None:
            ex = exclude.resolve()
            found = [f for f in found if Path(f).resolve() != ex]
        if found:
            print(f"· 没指定 -s，自动使用 {INPUT_DIR}/ 里的 {len(found)} 个文件")
            for f in found:
                print(f"    {Path(f).name}")
        return found
    return srcs


def _resolve_template(explicit: str | None) -> Path | None:
    if explicit:
        return Path(explicit)
    found = [Path(f) for f in _discover_inputs() if Path(f).suffix.lower() in (".xlsx", ".xlsm", ".xls")]
    if len(found) == 1:
        print(f"· 没指定 -t，自动把 {INPUT_DIR}/{found[0].name} 当作目标表")
        return found[0]
    return None


def _gather(sources: list[str], log=print, pages: list[int] | None = None,
            year_hint: int | None = None, ocr_dpi: int = 250):
    from .records import RecordStore
    from .sources import extract_any

    store = RecordStore()
    all_notes: list[str] = []
    for s in sources:
        p = Path(s)
        if not p.exists():
            print(f"  ! 找不到文件：{p}")
            continue
        print(f"· 读取 {p.name}")
        sub, notes = extract_any(p, log=log, pages=pages, year_hint=year_hint, ocr_dpi=ocr_dpi)
        store.extend(sub.records)
        store.blocks.extend(getattr(sub, "blocks", []))
        all_notes.extend(notes)
    return store, all_notes


def cmd_extract(args) -> int:
    from .sources import SUPPORTED

    sources = _resolve_sources(args.source)
    if not sources:
        print(f"! 没有数据来源。把年鉴 PDF / 照片放进 {INPUT_DIR}/ 目录，或用 -s 指定文件")
        return 2
    bad = [s for s in sources if Path(s).suffix.lower() not in SUPPORTED]
    if bad:
        print(f"! 不支持的格式：{bad}")
    store, notes = _gather(sources, pages=_parse_pages(args.pages), year_hint=_year_arg(args))
    if not len(store):
        print("没抽到任何记录。可能原因：PDF 是扫描件（无文字层）、表格无规则、或年份不在表内。")
        for n in notes[:5]:
            print("  ·", n)
        return 2

    out = Path(args.out) if args.out else Path(OUT_DIR_DEFAULT) / f"记录库_{_stamp()}.csv"
    store.save_csv(out)
    print(f"\n共抽到 {len(store)} 条记录 → {out}")
    print(f"识别出的指标名 {len(store.all_indicator_names())} 个，例如：")
    for n in store.all_indicator_names()[:20]:
        print("  -", n)
    years = sorted({r.year for r in store.records})
    if years:
        print(f"年份覆盖：{years[0]}–{years[-1]}（{len(years)} 个）")
    for n in notes[:5]:
        print("  !", n)
    return 0


def cmd_fill(args) -> int:
    from openpyxl import load_workbook

    from .fill import apply_year_range, fill_template
    from .report import print_summary, write_html, write_items_csv
    from .template import choose_sheet

    tpl = _resolve_template(args.template)
    if tpl is None:
        found = [Path(f).name for f in _discover_inputs() if Path(f).suffix.lower().startswith(".xls")]
        if found:
            print(f"! {INPUT_DIR}/ 里有多个 Excel（{', '.join(found)}），用 -t 指定哪个是目标表")
        else:
            print(f"! 没找到目标表。把要填的 Excel 放进 {INPUT_DIR}/ 目录，或用 -t 指定路径")
        return 2
    if not tpl.exists():
        print(f"! 找不到模板：{tpl}")
        return 2

    sources = _resolve_sources(args.source, exclude=tpl)
    if not sources:
        print(f"! 没有数据来源。把年鉴 PDF / 照片放进 {INPUT_DIR}/ 目录，或用 -s 指定文件")
        return 2

    store, notes = _gather(sources, pages=_parse_pages(getattr(args, "pages", None)), year_hint=_year_arg(args))
    if not len(store):
        print("没抽到任何记录，先跑 extract 看看来源文件里读到了什么：")
        print(f"  run.bat extract -s \"{sources[0]}\"")
        return 2

    out_dir = Path(args.outdir) if args.outdir else Path(OUT_DIR_DEFAULT)
    out_dir.mkdir(parents=True, exist_ok=True)
    rec_csv = store.save_csv(out_dir / f"记录库_{_stamp()}.csv")

    wb, layout = choose_sheet(tpl, args.sheet)
    apply_year_range(layout, _parse_years(args.years))
    if args.only:
        keys = [k.strip() for k in args.only.split(",") if k.strip()]
        layout.indicator_rows = {r: lab for r, lab in layout.indicator_rows.items()
                                 if any(k in lab for k in keys)}
    if not layout.indicator_rows:
        print("! 模板里筛完没有可填的指标行")
        return 2

    print(f"\n· 模板：{layout.describe()}")
    print(f"· 记录库 {len(store)} 条，开始匹配填充…")
    result = fill_template(
        wb, layout, store,
        min_score=args.min_score, overwrite=args.overwrite, apply_low=args.apply_low,
        mark=args.mark, convert_units=not args.no_convert,
        conflict_policy=args.conflict,
        log=lambda m: print("   ", m),
    )

    out_xlsx = Path(args.out) if args.out else out_dir / f"{tpl.stem}_已填_{_stamp()}.xlsx"
    out_xlsx.parent.mkdir(parents=True, exist_ok=True)
    wb.save(out_xlsx)

    items_csv = write_items_csv(out_dir / f"填报明细_{_stamp()}.csv", result)
    report = write_html(
        out_dir / f"填报报告_{_stamp()}.html", result, store=store,
        sources=sources, target=str(tpl), records_csv=str(rec_csv.name),
    )

    print()
    print_summary(result)
    print(f"\n✓ 结果表   {out_xlsx}")
    print(f"✓ 报告     {report}")
    print(f"✓ 明细     {items_csv}")
    print(f"✓ 记录库   {rec_csv}")
    for n in notes[:5]:
        print("  !", n)
    if args.open:
        try:
            import os
            os.startfile(str(report))  # Windows
        except Exception:
            pass
    return 0


def cmd_build(args) -> int:
    from .builder import BuildSpec, build_workbook, resolve_indicators, years_from_store
    from .fill import fill_template
    from .report import print_summary, write_html, write_items_csv

    sources = _resolve_sources(args.source)
    if not sources:
        print(f"! 没有数据来源。把年鉴 PDF / 照片放进 {INPUT_DIR}/ 目录，或用 -s 指定文件")
        return 2

    store, notes = _gather(sources, pages=_parse_pages(getattr(args, "pages", None)), year_hint=_year_arg(args))
    if not len(store):
        print("没抽到任何记录，先跑 extract 看看来源文件里读到了什么：")
        print(f"  run.bat extract -s \"{sources[0]}\"")
        return 2

    years = years_from_store(store, _parse_years(args.years))
    if not years:
        print("! 记录里没有年份，无法建时间序列表")
        return 2
    wanted = [k for k in (args.indicators or "").split(",") if k.strip()] or None
    indicators = resolve_indicators(store, wanted)
    if not indicators:
        print("! 没有可用的指标")
        return 2

    out_dir = Path(args.outdir) if args.outdir else Path(OUT_DIR_DEFAULT)
    out_dir.mkdir(parents=True, exist_ok=True)
    rec_csv = store.save_csv(out_dir / f"记录库_{_stamp()}.csv")

    spec = BuildSpec(title=args.title or "指标汇总表", indicators=indicators,
                     years=years, sources=sources)
    wb, layout = build_workbook(store, spec)
    print(f"\n· 新建汇总表：{len(indicators)} 个指标 × {len(years)} 个年份（{years[0]}–{years[-1]}）")
    result = fill_template(wb, layout, store, min_score=args.min_score,
                           overwrite=True, apply_low=args.apply_low,
                           mark=args.mark, convert_units=not args.no_convert,
                           conflict_policy=args.conflict)

    out_xlsx = Path(args.out) if args.out else out_dir / f"汇总表_{_stamp()}.xlsx"
    out_xlsx.parent.mkdir(parents=True, exist_ok=True)
    wb.save(out_xlsx)

    items_csv = write_items_csv(out_dir / f"填报明细_{_stamp()}.csv", result)
    report = write_html(out_dir / f"填报报告_{_stamp()}.html", result, store=store,
                        sources=sources, target=str(out_xlsx), records_csv=str(rec_csv))

    print()
    print_summary(result)
    print(f"\n✓ 汇总表  {out_xlsx}")
    print(f"✓ 报告    {report}")
    print(f"✓ 明细    {items_csv}")
    for n in notes[:5]:
        print("  !", n)
    if args.open:
        try:
            import os
            os.startfile(str(report))
        except Exception:
            pass
    return 0


def cmd_tables(args) -> int:
    """把识别到的表原样导出：行=类别（如地级市），列=该表自己的指标，一年一张表。"""
    from .workspace import build_tables_workbook

    sources = _resolve_sources(args.source)
    if not sources:
        print(f"! 没有数据来源。把文件放进 {INPUT_DIR}/，或用 -s 指定")
        return 2

    store, notes = _gather(sources, pages=_parse_pages(args.pages), year_hint=_year_arg(args))
    if not store.blocks:
        print("没还原出任何表格。")
        print("  可能原因：文字层是坏 OCR（会自动重识别）、表格没有表头、或只有文字没有表。")
        for n in notes[:5]:
            print("  ·", n)
        return 2

    out_dir = Path(args.outdir) if args.outdir else Path(OUT_DIR_DEFAULT)
    out_dir.mkdir(parents=True, exist_ok=True)
    blob = build_tables_workbook(store.blocks)
    out = Path(args.out) if args.out else out_dir / f"还原表格_{_stamp()}.xlsx"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(blob)

    print(f"\n共 {len(store.blocks)} 张表 → {out}")
    for i, b in enumerate(store.blocks[:40]):
        year = b.get("year") or "—"
        print(f"  [{i:>2}] {b['title'][:34]:<34} {year}  "
              f"{len(b['rows'])} 行 × {len(b['columns'])} 列")
    if len(store.blocks) > 40:
        print(f"  … 还有 {len(store.blocks) - 40} 张")
    for n in notes[:5]:
        print("  !", n)
    return 0


def cmd_selftest(args) -> int:
    import sys
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent
    sys.path.insert(0, str(root))
    from tools.selftest import main as run

    return run()


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="stat-agent",
        description="年鉴/报表数据智能体：从 PDF、Excel、图片里抽出指标数值，填进你准备好的 Excel。",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p.add_argument("-v", "--version", action="version", version=f"stat-agent {__version__}")
    sub = p.add_subparsers(dest="cmd")

    pi = sub.add_parser("info", help="检查运行环境（依赖、OCR 可用性）")
    pi.set_defaults(func=cmd_info)

    ps = sub.add_parser("selftest", help="跑端到端自检（造样例→抽取→填充→校验）")
    ps.set_defaults(func=cmd_selftest)

    pe = sub.add_parser("extract", help="只抽取、不填表，产出记录库 CSV 供核对")
    pe.add_argument("-s", "--source", nargs="+", help="PDF / Excel / 图片 / CSV / TXT；不给则用 input/ 全部文件")
    pe.add_argument("-o", "--out", help="记录库 CSV 输出路径")
    pe.add_argument("-p", "--pages", help="只读这些页，如 1-20,35（大 PDF 提速用）")
    pe.add_argument("--year", type=int, help="整表只有一年数据时，用这一年打标（截面表）")
    pe.set_defaults(func=cmd_extract)

    pf = sub.add_parser("fill", help="抽取并填进目标 Excel")
    pf.add_argument("-t", "--template", help="你要填的目标 Excel；不给则自动取 input/ 里唯一的 Excel")
    pf.add_argument("-s", "--source", nargs="+", help="数据来源，可多个；不给则用 input/ 全部文件")
    pf.add_argument("-y", "--years", help="年份范围，如 2015-2023")
    pf.add_argument("-p", "--pages", help="只读 PDF 的这些页，如 1-20,35")
    pf.add_argument("--year", type=int, help="整表只有一年数据时，用这一年打标（截面表）")
    pf.add_argument("-o", "--out", help="输出 xlsx 路径")
    pf.add_argument("--outdir", help="报告/中间文件目录，默认 out/")
    pf.add_argument("--sheet", help="模板里的工作表名，默认自动找")
    pf.add_argument("--only", help="只填指标名包含这些关键词的行，逗号分隔")
    pf.add_argument("--min-score", type=float, default=85.0, help="指标名匹配阈值，默认 85")
    pf.add_argument("--overwrite", action="store_true", help="覆盖模板里已有的数值")
    pf.add_argument("--apply-low", action="store_true", help="低于阈值的候选也写入（并标黄）")
    pf.add_argument("--mark", action="store_true", help="给缺漏/低置信度格子填充底色")
    pf.add_argument("--no-convert", action="store_true", help="不做单位换算")
    pf.add_argument("--conflict", choices=["latest", "first", "skip"], default="latest",
                    help="多本年鉴对同一年数值不一致时：latest=用最新那本（默认）/ first=用先读的 / skip=留空待人工定")
    pf.add_argument("--open", action="store_true", help="完成后打开 HTML 报告")
    pf.set_defaults(func=cmd_fill)

    pb = sub.add_parser("build", help="没有模板：直接生成一张汇总表并填好")
    pb.add_argument("-s", "--source", nargs="+", help="数据来源，可多个；不给则用 input/ 全部文件")
    pb.add_argument("-i", "--indicators", help="要哪几条指标，逗号分隔；不给就自动取覆盖年份最多的")
    pb.add_argument("-y", "--years", help="年份范围，如 2015-2023")
    pb.add_argument("-p", "--pages", help="只读 PDF 的这些页，如 1-20,35")
    pb.add_argument("--year", type=int, help="整表只有一年数据时，用这一年打标（截面表）")
    pb.add_argument("-o", "--out", help="输出 xlsx 路径")
    pb.add_argument("--outdir", help="报告/中间文件目录，默认 out/")
    pb.add_argument("--title", help="表标题")
    pb.add_argument("--min-score", type=float, default=85.0, help="指标名匹配阈值，默认 85")
    pb.add_argument("--apply-low", action="store_true", help="低于阈值的候选也写入（并标黄）")
    pb.add_argument("--mark", action="store_true", help="给缺漏/低置信度格子填充底色")
    pb.add_argument("--no-convert", action="store_true", help="不做单位换算")
    pb.add_argument("--conflict", choices=["latest", "first", "skip"], default="latest",
                    help="多本年鉴数值不一致时：latest（默认）/ first / skip")
    pb.add_argument("--open", action="store_true", help="完成后打开 HTML 报告")
    pb.set_defaults(func=cmd_build)

    pt = sub.add_parser("tables", help="把识别到的表原样导出：行=类别，列=该表指标，一年一张表")
    pt.add_argument("-s", "--source", nargs="+", help="数据来源；不给则用 input/ 全部文件")
    pt.add_argument("-o", "--out", help="输出 xlsx 路径")
    pt.add_argument("--outdir", help="输出目录，默认 out/")
    pt.add_argument("-p", "--pages", help="只读 PDF 的这些页，如 300-320")
    pt.add_argument("--year", type=int, help="表里没写年份时，用这一年打标")
    pt.set_defaults(func=cmd_tables)

    po = sub.add_parser("ocr", help="单张图片转文字（调试用）")
    po.add_argument("-i", "--image", required=True)
    po.add_argument("-o", "--out")
    po.set_defaults(func=cmd_ocr)
    return p


def main(argv: list[str] | None = None) -> int:
    _utf8_stdout()
    parser = build_parser()
    args = parser.parse_args(argv)
    if not getattr(args, "cmd", None):
        parser.print_help()
        return 1
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
