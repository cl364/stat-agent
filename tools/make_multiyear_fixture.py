"""造两本“不同年份版本”的年鉴，用来验证多 PDF 合并时的取值规则。

年鉴 GDP 数据会被修订：2019 年数字在 2021 版里是 53717.75，在 2024 版里修订成
54259.20。两本一起喂进去，到底该用哪个？这两个文件就是给这个问题准备的。
"""
from __future__ import annotations

from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

SAMPLES = Path(__file__).resolve().parent.parent / "samples"

# 2015–2018 两版一致；2019、2020 在 2024 版里被修订
BASE = {
    2015: (37002.16, 4218.70, 18156.11, 14627.35),
    2016: (40249.28, 4288.42, 18667.32, 17293.54),
    2017: (44552.83, 4339.44, 19308.17, 20905.22),
    2018: (48055.86, 4289.38, 22038.83, 21727.65),
    2019: (53717.75, 4635.40, 23475.89, 25606.46),
    2020: (54997.07, 4950.79, 22826.33, 27219.95),
}
REVISED = {
    2019: (54259.20, 4655.10, 23671.20, 25932.90),
    2020: (55435.18, 4973.25, 22998.44, 27463.49),
    2021: (58887.41, 5062.50, 23705.13, 30119.78),
    2022: (61345.05, 5234.88, 25286.32, 30823.85),
    2023: (59132.39, 5171.28, 24089.24, 29871.87),
}


def _font() -> str:
    try:
        pdfmetrics.getFont("STSong-Light")
    except Exception:
        pdfmetrics.registerFont(UnicodeCIDFont("STSong-Light"))
    return "STSong-Light"


def make_yearbook(path: Path, title: str, data: dict[int, tuple]) -> Path:
    fname = _font()
    title_style = ParagraphStyle("t", fontName=fname, fontSize=13, leading=20, alignment=1)
    note_style = ParagraphStyle("n", fontName=fname, fontSize=8, leading=12)

    doc = SimpleDocTemplate(str(path), pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm,
                            topMargin=18 * mm, bottomMargin=16 * mm, title=title)
    story = [Paragraph(title, title_style), Spacer(1, 6),
             Paragraph("表2-1  全省生产总值", title_style), Spacer(1, 4)]

    rows = [["年份", "地区生产总值（亿元）", "第一产业（亿元）", "第二产业（亿元）", "第三产业（亿元）"]]
    for y in sorted(data):
        g, p1, p2, p3 = data[y]
        rows.append([str(y), f"{g:,.2f}", f"{p1:,.2f}", f"{p2:,.2f}", f"{p3:,.2f}"])

    t = Table(rows, colWidths=[26 * mm, 38 * mm, 34 * mm, 34 * mm, 34 * mm])
    t.setStyle(TableStyle([
        ("FONTNAME", (0, 0), (-1, -1), fname),
        ("FONTSIZE", (0, 0), (-1, -1), 8.5),
        ("GRID", (0, 0), (-1, -1), 0.4, colors.black),
        ("BACKGROUND", (0, 0), (-1, 0), colors.Color(0.92, 0.92, 0.92)),
        ("ALIGN", (1, 0), (-1, -1), "RIGHT"),
        ("TOPPADDING", (0, 0), (-1, -1), 3),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
    ]))
    story.append(t)
    story.append(Spacer(1, 8))
    story.append(Paragraph("注：本表按当年价格计算。", note_style))
    doc.build(story)
    return path


def main() -> None:
    SAMPLES.mkdir(parents=True, exist_ok=True)
    a = make_yearbook(SAMPLES / "年鉴2021-修订对比.pdf", "河南统计年鉴 2021（测试样例）", BASE)
    b = make_yearbook(SAMPLES / "年鉴2024-修订对比.pdf", "河南统计年鉴 2024（测试样例）", {**BASE, **REVISED})
    print(f"2021版  {a}")
    print(f"2024版  {b}")


if __name__ == "__main__":
    main()
