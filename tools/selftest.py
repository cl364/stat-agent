"""端到端自检：造样例 → 抽 PDF → 抽图片 → 填模板 → 校验每个格子。

跑法：
    python tools/selftest.py
全部通过才说明这条链路在你机器上是通的（依赖齐、OCR 能用、数字解析对）。
"""
from __future__ import annotations

import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from openpyxl import load_workbook  # noqa: E402

from agent.builder import BuildSpec, build_workbook  # noqa: E402
from agent.fill import fill_template  # noqa: E402
from agent.records import Record, RecordStore  # noqa: E402
from agent.sources import extract_any  # noqa: E402
from agent.template import choose_sheet  # noqa: E402

PASS, FAIL = "[PASS]", "[FAIL]"
failures: list[str] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    print(f"{PASS if cond else FAIL} {name}" + (f"  {detail}" if detail else ""))
    if not cond:
        failures.append(name)


def main() -> int:
    from tools.make_fixture import make_pdf, make_template

    tmp = Path(tempfile.mkdtemp(prefix="stat-agent-"))
    pdf = make_pdf(ROOT / "samples" / "河南统计年鉴2024-样例.pdf")
    tpl = make_template(ROOT / "samples" / "指标汇总模板.xlsx")

    # ---------- 1. PDF 抽取 ----------
    store, _notes = extract_any(pdf)
    check("PDF 抽到 59 条记录（含表名带年份的截面表）", len(store) == 59, f"实际 {len(store)}")
    r, score, _ = store.find("地区生产总值", 2019)
    check("GDP 2019 = 53717.75", r is not None and abs(r.value - 53717.75) < 1e-6,
          f"实际 {r.value if r else None}")
    r, _, _ = store.find("农村居民人均可支配收入", 2023)
    check("农村收入 2023 = 20487", r is not None and abs(r.value - 20487) < 1e-6,
          f"实际 {r.value if r else None}")
    r, _, _ = store.find("地区生产总值", 2015)
    check("单位为亿元", r is not None and r.unit == "亿元", f"实际 {r.unit if r else None}")
    r, _, _ = store.find("地区生产总值", 2014)
    check("不存在的年份返回 None", r is None)

    # 表名里写着（2023年）的截面表，现在会自动打上 2023 年
    r, _, _ = store.find("郑州市", 2023)
    check("截面表自动取表名里的年份：郑州 2023 = 13617.84",
          r is not None and abs(r.value - 13617.84) < 1e-6, f"实际 {r.value if r else None}")

    # ---------- 2. 序号守卫 ----------
    bad, bad_score, _ = store.find("第二产业", 2019, min_score=50)
    check("第二产业 2019 = 23475.89（没串到第一产业）",
          bad is not None and abs(bad.value - 23475.89) < 1e-6,
          f"实际 {bad.value if bad else None}")
    low = store.candidates("第五产业", min_score=0.0)
    check("“第五产业”不会匹配到任一产业（序号冲突）",
          all(k not in ("第一产业", "第二产业", "第三产业") for _s, k in low),
          f"候选 {[k for _s, k in low][:3]}")

    # ---------- 3. 填模板 ----------
    wb, layout = choose_sheet(tpl)
    result = fill_template(wb, layout, store, min_score=85.0)
    out = tmp / "filled.xlsx"
    wb.save(out)
    ws = load_workbook(out)["汇总"]
    check("模板识别为“年份为列”", layout.orientation == "years_cols")
    check("C3（GDP 2019）= 53717.75", abs((ws["C3"].value or 0) - 53717.75) < 1e-6, f"实际 {ws['C3'].value}")
    check("B3 原有值未被覆盖", abs((ws["B3"].value or 0) - 48055.86) < 1e-6, f"实际 {ws['B3'].value}")
    check("G7（居民收入 2023）= 29932", abs((ws["G7"].value or 0) - 29932) < 1e-6, f"实际 {ws['G7'].value}")
    check("B7（居民收入 2018）留空", ws["B7"].value is None, f"实际 {ws['B7'].value}")
    check("B10（年末总人口）留空", ws["B10"].value is None)
    check("汇总数字对得上：已填 38 格", result.filled == 38, f"实际 {result.filled}")

    # ---------- 4. 单位换算 ----------
    s2 = RecordStore()
    s2.add(Record(indicator="地区生产总值", year=2020, value=549970700.0, unit="万元"))
    wb2, layout2 = build_workbook(s2, BuildSpec("换算测试", ["地区生产总值（亿元）"], [2020], []))
    fill_template(wb2, layout2, s2, min_score=85.0, overwrite=True)
    got = wb2["汇总"]["B3"].value
    check("万元 → 亿元 自动换算", got is not None and abs(got - 54997.07) < 1e-6, f"实际 {got}")

    # ---------- 4b. 多本年鉴冲突 ----------
    from tools.make_multiyear_fixture import make_yearbook
    from tools.make_multiyear_fixture import BASE, REVISED

    yb_old = make_yearbook(ROOT / "samples" / "年鉴2021-修订对比.pdf", "河南统计年鉴 2021（测试样例）", BASE)
    yb_new = make_yearbook(ROOT / "samples" / "年鉴2024-修订对比.pdf", "河南统计年鉴 2024（测试样例）",
                           {**BASE, **REVISED})
    s3 = RecordStore()
    for p in (yb_old, yb_new):          # 故意先放旧本
        sub, _ = extract_any(p)
        s3.extend(sub.records)

    m = s3.resolve("地区生产总值", 2019)
    check("冲突被识别出来", m.conflict, f"value={m.value}")
    check("旧本先读，默认仍取新版 54259.20",
          m.value is not None and abs(m.value - 54259.20) < 1e-6, f"实际 {m.value}")
    check("冲突里带出另一本的数值 53717.75",
          any(abs(a.value - 53717.75) < 1e-6 for a in m.alternatives),
          str([a.value for a in m.alternatives]))
    m_first = s3.resolve("地区生产总值", 2019, policy="first")
    check("policy=first 时取先读的旧版 53717.75",
          abs((m_first.value or 0) - 53717.75) < 1e-6, f"实际 {m_first.value}")
    m_ok = s3.resolve("地区生产总值", 2017)
    check("两本一致的年份不算冲突", not m_ok.conflict, f"value={m_ok.value}")

    wb4, layout4 = build_workbook(s3, BuildSpec("冲突测试", ["地区生产总值（亿元）"], [2017, 2019], []))
    res4 = fill_template(wb4, layout4, s3, min_score=85.0, overwrite=True)
    check("填表时冲突格标为 conflict", res4.conflicts == 1, f"{res4.conflicts} 格")
    check("冲突格仍然写入了新版数值",
          abs((wb4["汇总"]["C3"].value or 0) - 54259.20) < 1e-6, str(wb4["汇总"]["C3"].value))

    wb5, layout5 = build_workbook(s3, BuildSpec("冲突测试2", ["地区生产总值（亿元）"], [2019], []))
    fill_template(wb5, layout5, s3, min_score=85.0, overwrite=True, conflict_policy="skip")
    check("conflict_policy=skip 时冲突格留空", wb5["汇总"]["B3"].value is None,
          str(wb5["汇总"]["B3"].value))

    # ---------- 5. 图片 OCR ----------
    img = ROOT / "samples" / "表格照片-模拟.png"
    if img.exists():
        img_store, _ = extract_any(img)
        r, _, _ = img_store.find("地区生产总值", 2022)
        check("图片 OCR：GDP 2022 = 61345.05",
              r is not None and abs(r.value - 61345.05) < 1e-3,
              f"实际 {r.value if r else None}")
    else:
        print("[SKIP] 图片样例不存在，跳过 OCR 检测")

    # ---------- 6. 数字解析（曾经把 5137.66 读成 513） ----------
    from agent.normalize import parse_number

    cases = [("5137.66", 5137.66), ("1286.30", 1286.3), ("8553.79", 8553.79),
             ("54235.2", 54235.2), ("53,717.75", 53717.75), ("0.5", 0.5),
             ("1 286.30", 1286.3), ("-3.2", -3.2)]
    bad = [(s, got) for s, want in cases
           if (got := parse_number(s)) is None or abs(got - want) > 1e-6]
    check("千位数不带逗号也要读全（5137.66 不能变成 513）", not bad, str(bad))
    check("空值符号读成 None", parse_number("—") is None and parse_number("(亿元)") is None)

    # ---------- 7. 扫描版 PDF：无文字层 / 坏文字层 → 走 OCR ----------
    from agent.ocr import backends
    if not backends():
        print("[SKIP] 没有 OCR 后端，跳过扫描件检测")
    else:
        from agent.scanned import text_quality
        from tools.make_scan_fixture import make_bad_text_pdf, make_image_only_pdf

        scan = make_image_only_pdf(ROOT / "samples" / "扫描年鉴-无文字层.pdf")
        bad_layer = make_bad_text_pdf(ROOT / "samples" / "扫描年鉴-坏文字层.pdf")
        cache = tmp / "ocr_cache"

        s_scan, _ = extract_any(scan, year_hint=2004, ocr_cache_dir=cache)
        check("无文字层 PDF 也能抽出记录", len(s_scan.records) >= 16, f"{len(s_scan.records)} 条")
        r, _, _ = s_scan.find("地区生产总值", 1990)
        check("扫描件 OCR：GDP 1990 = 934.65",
              r is not None and abs(r.value - 934.65) < 1e-6, f"实际 {r.value if r else None}")
        r, _, _ = s_scan.find("地区生产总值", 2004)
        check("扫描件 OCR：GDP 2004 = 8553.79",
              r is not None and abs(r.value - 8553.79) < 1e-6, f"实际 {r.value if r else None}")
        r, _, _ = s_scan.find("郑州市", 2004)
        check("截面表用 --year 打标：郑州 2004 = 1286.30",
              r is not None and abs(r.value - 1286.3) < 1e-6, f"实际 {r.value if r else None}")

        import pdfplumber
        with pdfplumber.open(bad_layer) as pdf:
            q = text_quality(pdf.pages[0].extract_text() or "")
        check("坏文字层被判为不可信", q < 0.45, f"质量 {q:.2f}")

        s_bad, _ = extract_any(bad_layer, ocr_cache_dir=cache)
        r, _, _ = s_bad.find("地区生产总值", 2000)
        check("坏文字层自动改用 OCR：GDP 2000 = 5137.66",
              r is not None and abs(r.value - 5137.66) < 1e-6, f"实际 {r.value if r else None}")

        # 真实扫描页（用户提供的《2005 年鉴》表3-9 各市生产总值 2004）
        real = ROOT / "samples" / "真实扫描页-各市生产总值2004.png"
        if real.exists():
            s_real, _ = extract_any(real)
            check("真实扫描页：抽到 126 条", len(s_real.records) == 126, f"{len(s_real.records)} 条")
            r, _, _ = s_real.find("三门峡市第一产业", 2004)
            check("真实扫描页：三门峡第一产业 = 287720",
                  r is not None and abs(r.value - 287720) < 1e-6, f"实际 {r.value if r else None}")
            r, _, _ = s_real.find("三门峡市", 2004)
            check("真实扫描页：三门峡市生产总值 = 2746518（万元）",
                  r is not None and abs(r.value - 2746518) < 1e-6 and r.unit == "万元",
                  f"实际 {r.value if r else None} {r.unit if r else ''}")
            r, _, _ = s_real.find("三门峡市人均生产总值", 2004)
            check("真实扫描页：人均生产总值单位是元",
                  r is not None and r.unit == "元", f"实际 {r.unit if r else None}")

            # 还原表格：一行一个市，一列一个指标，跟年鉴那张表一样
            blk = s_real.blocks[0] if s_real.blocks else None
            check("还原表格：1 张表、18 行 × 7 列",
                  blk is not None and len(blk["rows"]) == 18 and len(blk["columns"]) == 7,
                  f"{len(blk['rows']) if blk else 0} 行 × {len(blk['columns']) if blk else 0} 列")
            names = [c["name"] for c in blk["columns"]] if blk else []
            check("还原表格：列名跟原表一致",
                  names == ["生产总值", "第一产业", "第二产业", "工业", "建筑业", "第三产业", "人均生产总值"],
                  str(names))
            check("还原表格：郑州第一格 = 13778886",
                  blk is not None and blk["rows"][0]["label"] == "郑州市"
                  and blk["rows"][0]["values"][0] == 13778886,
                  str(blk["rows"][0] if blk else None))

    print()
    if failures:
        print(f"✗ {len(failures)} 项未通过：{failures}")
        return 1
    print("✓ 全部通过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
