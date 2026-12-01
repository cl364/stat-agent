"""造两页「同名指标、不同年份」的迷你年鉴，用来验证跨年份合并。"""
from __future__ import annotations

import sys
from pathlib import Path

from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

CITIES = ["郑州市", "开封市", "洛阳市", "平顶山市", "安阳市", "鹤壁市"]


def _font() -> str:
    try:
        pdfmetrics.getFont("STSong-Light")
    except Exception:
        pdfmetrics.registerFont(UnicodeCIDFont("STSong-Light"))
    return "STSong-Light"


def make(out: Path, title: str, year: int, base: float, step: float) -> None:
    f = _font()
    st = ParagraphStyle("t", fontName=f, fontSize=13, leading=18)
    doc = SimpleDocTemplate(str(out), pagesize=A4, topMargin=18 * mm, bottomMargin=16 * mm,
                            leftMargin=18 * mm, rightMargin=18 * mm)
    rows = [["市", f"{year}年"]]
    for i, c in enumerate(CITIES):
        rows.append([c, f"{base + i * step:,.2f}"])
    t = Table(rows, colWidths=[70 * mm, 60 * mm])
    t.setStyle(TableStyle([
        ("FONTNAME", (0, 0), (-1, -1), f),
        ("FONTSIZE", (0, 0), (-1, -1), 10),
        ("GRID", (0, 0), (-1, -1), 0.5, "#888888"),
        ("BACKGROUND", (0, 0), (-1, 0), "#eeeeee"),
        ("ALIGN", (1, 0), (-1, -1), "RIGHT"),
    ]))
    doc.build([Paragraph(title, st), Spacer(1, 6), t])


if __name__ == "__main__":
    outdir = Path(sys.argv[1] if len(sys.argv) > 1 else "work/tmp")
    outdir.mkdir(parents=True, exist_ok=True)
    make(outdir / "merge_2004.pdf", "8-16各市城镇居民人均可支配收入（2004年）", 2004, 7000, 120)
    make(outdir / "merge_2005.pdf", "8-16各市城镇居民人均可支配收入（2005年）", 2005, 7600, 140)
    print("ok", outdir)
