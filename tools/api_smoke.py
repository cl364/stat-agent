"""界面接口冒烟测试：不点鼠标，直接把整条 HTTP 链路跑一遍。

需要先启动 server.py，然后：
    python tools/api_smoke.py --port 8777
"""
from __future__ import annotations

import argparse
import io
import json
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SAMPLES = ROOT / "samples"

failures: list[str] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    print(f"{'[PASS]' if cond else '[FAIL]'} {name}" + (f"  {detail}" if detail else ""))
    if not cond:
        failures.append(name)


def call(base: str, path: str, payload=None, raw: bytes | None = None, name: str | None = None):
    url = base + path
    if name:
        url += "?name=" + urllib.parse.quote(name)
    data = raw if raw is not None else (json.dumps(payload).encode() if payload is not None else None)
    req = urllib.request.Request(url, data=data, method="POST" if data is not None or path.startswith("/api/") else "GET")
    if payload is not None:
        req.add_header("Content-Type", "application/json")
    with urllib.request.urlopen(req, timeout=120) as r:
        body = r.read()
        if "json" in (r.headers.get("Content-Type") or ""):
            return r.status, json.loads(body.decode("utf-8")), r.headers
        return r.status, body, r.headers


def get(base: str, path: str):
    with urllib.request.urlopen(base + path, timeout=60) as r:
        return json.loads(r.read().decode("utf-8"))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8777)
    args = ap.parse_args()
    base = f"http://127.0.0.1:{args.port}"

    try:
        get(base, "/api/status")
    except Exception as e:
        print(f"连不上 {base}，先运行 python server.py：{e}")
        return 2

    # 清空 → 上传 → 分析
    call(base, "/api/clear", {})
    pdf = SAMPLES / "河南统计年鉴2024-样例.pdf"
    tpl = SAMPLES / "指标汇总模板.xlsx"
    call(base, "/api/upload", raw=pdf.read_bytes(), name=pdf.name)
    st, body, _ = call(base, "/api/upload", raw=tpl.read_bytes(), name="目标表.xlsx")
    check("模板自动识别为目标表", body["file"]["role"] == "template", body["file"]["role"])

    call(base, "/api/analyze", {})
    deadline = time.time() + 120
    while time.time() < deadline:
        s = get(base, "/api/status")
        if s["state"] != "running":
            break
        time.sleep(0.3)
    check("分析完成", s["state"] == "done", s.get("error", ""))

    # 同一个文件重复上传（用户改主意、重拖）—— 以前会把文件删掉导致 500
    st, again, _ = call(base, "/api/upload", raw=pdf.read_bytes(), name=pdf.name)
    check("重复上传同名文件不报错", st == 200 and again.get("ok") is True, str(again.get("error"))[:80])
    check("重复上传后文件还在", len(again["files"]) == 2, f"{len(again['files'])} 个")

    snap = get(base, "/api/snapshot")
    check("抽到 59 条记录（含表名带年份的截面表）", snap["stats"]["records"] == 59, str(snap["stats"]))
    check("识别出 15 个指标", snap["stats"]["indicators"] == 15, str(snap["stats"]["indicators"]))
    check("目标表被读成 8 行指标", snap["template"] is not None and len(snap["template"]["rows"]) == 8)
    matched = [i for i in snap["indicators"] if i["matchRow"]]
    check("7 个指标都匹配到模板行", len(matched) == 7, f"{len(matched)} 个")

    # 界面默认只勾“匹配上目标表”的指标，这里照做
    keys = [i["key"] for i in snap["indicators"] if i["matchRow"]]
    check("7 个指标匹配到目标表", len(keys) == 7, str(len(keys)))
    st, table, _ = call(base, "/api/build", {"keys": keys, "yearRange": [2018, 2023]})
    rows = {r["label"]: r for r in table["rows"]}
    check("汇总表 8 行", len(table["rows"]) == 8, str(len(table["rows"])))
    gdp = rows.get("地区生产总值（亿元）")
    cell = next((c for c in gdp["cells"] if c["year"] == 2019), None) if gdp else None
    check("GDP 2019 = 53717.75", cell is not None and abs((cell["value"] or 0) - 53717.75) < 1e-6,
          str(cell))
    b2018 = next((c for c in gdp["cells"] if c["year"] == 2018), None) if gdp else None
    check("GDP 2018 保留原值", b2018 is not None and b2018["status"] == "kept"
          and abs((b2018["value"] or 0) - 48055.86) < 1e-6, str(b2018))
    check("没有出现重复的“附加”行", not any(r["kind"] == "extra" for r in table["rows"]),
          str([r["label"] for r in table["rows"] if r["kind"] == "extra"]))

    # 取消勾选一个 → 该行应变成 skipped
    fewer = [k for k in keys if k != gdp["matched"]]
    _, t2, _ = call(base, "/api/build", {"keys": fewer, "yearRange": [2018, 2023]})
    g2 = next((r for r in t2["rows"] if r["label"].startswith("地区生产总值")), None)
    statuses = {c["status"] for c in g2["cells"]} if g2 else set()
    check("取消勾选后该行变为“未勾选”", statuses and statuses <= {"skipped"}, str(statuses))

    # 手工改一格 + 候选来源
    cid = f"{gdp['label']}|2019"
    check("每格都带稳定 id", cell is not None and cell["id"] == cid, str(cell.get("id") if cell else None))
    check("格子带出来源候选", bool(cell and cell["candidates"]),
          str(len(cell["candidates"]) if cell else 0))
    _, t3, _ = call(base, "/api/build",
                    {"keys": keys, "yearRange": [2018, 2023], "overrides": {cid: 99999}})
    row3 = next((r for r in t3["rows"] if r["label"] == gdp["label"]), None)
    c3 = next((c for c in row3["cells"] if c["year"] == 2019), None) if row3 else None
    check("手工值覆盖自动值", c3 is not None and abs((c3["value"] or 0) - 99999) < 1e-6
          and c3["manual"], str(c3))
    _, t4, _ = call(base, "/api/build",
                    {"keys": keys, "yearRange": [2018, 2023], "overrides": {cid: None}})
    row4 = next((r for r in t4["rows"] if r["label"] == gdp["label"]), None)
    c4 = next((c for c in row4["cells"] if c["year"] == 2019), None) if row4 else None
    check("手工留空（null）生效", c4 is not None and c4["value"] is None and c4["manual"], str(c4))

    # 导出（带一个手工值）
    st, blob, headers = call(base, "/api/export",
                             {"keys": keys, "yearRange": [2018, 2023], "overrides": {cid: 88888}})
    check("导出返回 xlsx", isinstance(blob, bytes) and blob[:2] == b"PK", f"{len(blob)} bytes")
    from openpyxl import load_workbook

    wb = load_workbook(io.BytesIO(blob))
    ws = wb[snap["template"]["sheet"]]
    check("导出表里 C3 写进了手工值 88888",
          abs((ws["C3"].value or 0) - 88888) < 1e-6, str(ws["C3"].value))
    check("导出的表保留了原有值 B3", abs((ws["B3"].value or 0) - 48055.86) < 1e-6, str(ws["B3"].value))
    check("没有多余的“附加指标”工作表", "附加指标" not in wb.sheetnames, str(wb.sheetnames))

    print()
    if failures:
        print(f"✗ {len(failures)} 项未通过：{failures}")
        return 1
    print("✓ 接口全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
