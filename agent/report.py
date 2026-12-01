"""报告：让人能在 30 秒内判断“这次填得对不对”。"""
from __future__ import annotations

import csv
import html
import time
from pathlib import Path

from .fill import FillResult
from .records import RecordStore

STATUS_LABEL = {
    "filled": "已填",
    "converted": "已填(换单位)",
    "kept": "保留原值",
    "missing": "未找到",
    "low_confidence": "待确认",
    "conflict": "来源冲突",
    "skipped": "未勾选",
}
STATUS_CLASS = {
    "filled": "ok",
    "converted": "ok2",
    "kept": "keep",
    "missing": "bad",
    "low_confidence": "warn",
    "conflict": "warn",
    "skipped": "keep",
}


def write_items_csv(path: str | Path, result: FillResult) -> Path:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    rows = [i.as_row() for i in result.items]
    fields = ["工作表", "单元格", "指标", "年份", "状态", "值", "匹配度", "命中指标", "源单位", "目标单位", "说明"]
    with p.open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        for r in rows:
            r["状态"] = STATUS_LABEL.get(r["状态"], r["状态"])
            w.writerow(r)
    return p


def _fmt_value(v) -> str:
    if v is None:
        return ""
    if isinstance(v, float):
        if abs(v - round(v)) < 1e-9:
            return f"{v:,.0f}"
        return f"{v:,.4f}".rstrip("0").rstrip(".")
    return str(v)


def write_html(path: str | Path, result: FillResult, store: RecordStore | None = None,
               sources: list[str] | None = None, target: str = "", records_csv: str = "") -> Path:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    layout = result.layout
    total = len(result.items)

    rows_html = []
    for i in result.items:
        cls = STATUS_CLASS.get(i.status, "")
        rows_html.append(
            "<tr class='{cls}'><td>{cell}</td><td class='ind'>{ind}</td><td>{year}</td>"
            "<td class='num'>{val}</td><td>{status}</td><td class='score'>{score}</td>"
            "<td class='note'>{note}</td></tr>".format(
                cls=cls, cell=html.escape(i.cell), ind=html.escape(i.indicator),
                year=i.year, val=html.escape(_fmt_value(i.value)),
                status=STATUS_LABEL.get(i.status, i.status),
                score=f"{i.score:.0f}" if i.score else "",
                note=html.escape(i.note or ("命中：" + i.matched if i.matched else "")),
            ))

    missing = [i for i in result.items if i.status == "missing"]
    low = [i for i in result.items if i.status == "low_confidence"]
    conflicts = [i for i in result.items if i.status == "conflict"]
    ind_names = store.all_indicator_names() if store else []
    ind_list = "".join(f"<li>{html.escape(n)}</li>" for n in ind_names[:400])

    conflict_block = ""
    if conflicts:
        rows = "".join(
            "<tr><td>{}</td><td class='ind'>{}</td><td>{}</td><td class='note'>{}</td></tr>".format(
                html.escape(c.cell), html.escape(c.indicator), c.year, html.escape(c.note))
            for c in conflicts[:200])
        conflict_block = f"""
<h2>来源冲突（{len(conflicts)} 格）</h2>
<div class="hint">同一指标同一年份，不同年鉴给出了不同数值。已按“最新那本年鉴优先”写入，
下表列出全部候选，请确认是否采纳。</div>
<table><thead><tr><th>单元格</th><th>指标</th><th>年份</th><th>各来源给的值</th></tr></thead>
<tbody>{rows}</tbody></table>"""

    doc = f"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<title>填报报告 {html.escape(Path(target).name) if target else ''}</title>
<style>
 body{{font-family:"Microsoft YaHei",-apple-system,Segoe UI,sans-serif;margin:0;background:#f6f7f9;color:#1f2328}}
 .wrap{{max-width:1180px;margin:0 auto;padding:28px 20px 60px}}
 h1{{font-size:22px;margin:0 0 6px}} .sub{{color:#6b7280;font-size:13px;margin-bottom:22px}}
 .cards{{display:flex;gap:12px;flex-wrap:wrap;margin-bottom:22px}}
 .card{{background:#fff;border:1px solid #e5e7eb;border-radius:10px;padding:14px 18px;min-width:130px}}
 .card b{{display:block;font-size:24px;line-height:1.2}} .card span{{font-size:12px;color:#6b7280}}
 .card.g b{{color:#15803d}} .card.y b{{color:#b45309}} .card.r b{{color:#b91c1c}}
 table{{width:100%;border-collapse:collapse;background:#fff;border:1px solid #e5e7eb;border-radius:10px;overflow:hidden;font-size:13px}}
 th,td{{padding:7px 10px;border-bottom:1px solid #f0f1f3;text-align:left;vertical-align:top}}
 th{{background:#fafbfc;font-weight:600;position:sticky;top:0}}
 tr.ok td{{background:#f0fdf4}} tr.ok2 td{{background:#ecfdf5}}
 tr.keep td{{background:#f8fafc;color:#6b7280}} tr.bad td{{background:#fef2f2}}
 tr.warn td{{background:#fffbeb}}
 td.num{{text-align:right;font-variant-numeric:tabular-nums;font-weight:600}}
 td.score{{text-align:right;color:#6b7280}} td.note{{color:#6b7280;font-size:12px}}
 td.ind{{max-width:260px}}
 h2{{font-size:15px;margin:30px 0 10px}} .hint{{color:#6b7280;font-size:12px;margin:6px 0 12px}}
 .box{{background:#fff;border:1px solid #e5e7eb;border-radius:10px;padding:6px 18px;max-height:320px;overflow:auto}}
 ul{{columns:3;column-gap:24px;font-size:12px;margin:0;padding-left:18px}}
 code{{background:#f3f4f6;padding:1px 5px;border-radius:4px}}
</style></head><body><div class="wrap">
<h1>年报数据填报报告</h1>
<div class="sub">目标表：<code>{html.escape(target or '—')}</code> ·
来源：{html.escape('、'.join(sources or []) or '—')} ·
生成于 {time.strftime('%Y-%m-%d %H:%M')}</div>
{('<div class="sub">模板识别：' + html.escape(layout.describe()) + '</div>') if layout else ''}

<div class="cards">
  <div class="card g"><b>{result.count('filled') + result.count('converted')}</b><span>已填格数</span></div>
  <div class="card"><b>{result.count('kept')}</b><span>保留原值</span></div>
  <div class="card y"><b>{len(low) + len(conflicts)}</b><span>待复核</span></div>
  <div class="card r"><b>{len(missing)}</b><span>未找到</span></div>
  <div class="card"><b>{len(store) if store else 0}</b><span>抽取记录数</span></div>
  <div class="card"><b>{total}</b><span>模板待填格</span></div>
</div>
<div class="hint">绿 = 自动写入；灰 = 模板原有数据未动；黄 = 匹配度略低建议复核；红 = 没找到，需要你手工补。{f' 逐条明细见 <code>{html.escape(records_csv)}</code>' if records_csv else ''}</div>

{conflict_block}

<h2>逐格结果</h2>
<table><thead><tr><th>单元格</th><th>指标</th><th>年份</th><th>填入值</th><th>状态</th><th>匹配度</th><th>说明</th></tr></thead>
<tbody>{''.join(rows_html)}</tbody></table>

<h2>从来源里抽到的指标名（可用于核对 / 改模板用词）</h2>
<div class="hint">模板里的指标名和这里越接近，命中率越高。共 {len(ind_names)} 个。</div>
<div class="box"><ul>{ind_list}</ul></div>
</div></body></html>"""
    p.write_text(doc, encoding="utf-8")
    return p


def print_summary(result: FillResult) -> None:
    print("  " + result.summary())
    miss = [i for i in result.items if i.status == "missing"][:12]
    if miss:
        print("  未找到的格子（前 12 个）：")
        for i in miss:
            print(f"    {i.cell:>6}  {i.indicator} {i.year}" + (f"  ← {i.note}" if i.note else ""))
