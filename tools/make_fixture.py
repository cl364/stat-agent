"""生成一套“像样”的测试数据：一份年鉴 PDF + 一张待填的汇总模板。

用途是验证整条链路（PDF 表格 → 记录库 → 模板填充）在真实版式下能跑通，
而不是等用户的真文件到了才发现算法有洞。
"""
from __future__ import annotations

from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, Side

SAMPLES = Path(__file__).resolve().parent.parent / "samples"

GDP = {  # (生产总值, 第一产业, 第二产业, 第三产业) 亿元
    2015: (37002.16, 4218.70, 18156.11, 14627.35),
    2016: (40249.28, 4288.42, 18667.32, 17293.54),
    2017: (44552.83, 4339.44, 19308.17, 20905.22),
    2018: (48055.86, 4289.38, 22038.83, 21727.65),
    2019: (53717.75, 4635.40, 23475.89, 25606.46),
    2020: (54997.07, 4950.79, 22826.33, 27219.95),
    2021: (58887.41, 5062.50, 23705.13, 30119.78),
    2022: (61345.05, 5234.88, 25286.32, 30823.85),
    2023: (59132.39, 5171.28, 24089.24, 29871.87),
}

INCOME = {  # 居民人均可支配收入（元）：全体, 城镇, 农村
    2019: (23902.7, 34511.7, 16093.9),
    2020: (24810.0, 35480.0, 16615.0),
    2021: (26811.0, 38017.0, 18012.0),
    2022: (28222.0, 39755.0, 19167.0),
    2023: (29932.0, 41966.0, 20487.0),
}


def _font():
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.cidfonts import UnicodeCIDFont

    try:
        pdfmetrics.getFont("STSong-Light")
    except Exception:
        pdfmetrics.registerFont(UnicodeCIDFont("STSong-Light"))
    return "STSong-Light"


def make_pdf(path: Path) -> Path:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    fname = _font()
    title_style = ParagraphStyle("t", fontName=fname, fontSize=13, leading=20, alignment=1)
    note_style = ParagraphStyle("n", fontName=fname, fontSize=8, leading=12)

    def styled(data, col_widths, header_rows=1):
        t = Table(data, colWidths=col_widths, repeatRows=header_rows)
        t.setStyle(TableStyle([
            ("FONTNAME", (0, 0), (-1, -1), fname),
            ("FONTSIZE", (0, 0), (-1, -1), 8.5),
            ("GRID", (0, 0), (-1, -1), 0.4, colors.black),
            ("BACKGROUND", (0, 0), (-1, header_rows - 1), colors.Color(0.92, 0.92, 0.92)),
            ("ALIGN", (1, 0), (-1, -1), "RIGHT"),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("TOPPADDING", (0, 0), (-1, -1), 3),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
        ]))
        return t

    doc = SimpleDocTemplate(str(path), pagesize=A4,
                            leftMargin=18 * mm, rightMargin=18 * mm,
                            topMargin=18 * mm, bottomMargin=16 * mm,
                            title="河南统计年鉴2024（样例）")
    story = []

    # ---- 第 1 页：年份为行 ----
    story.append(Paragraph("河南统计年鉴 2024（测试样例）", title_style))
    story.append(Spacer(1, 6))
    story.append(Paragraph("表2-1  全省生产总值", title_style))
    story.append(Spacer(1, 4))
    data = [["年份", "地区生产总值（亿元）", "第一产业（亿元）", "第二产业（亿元）", "第三产业（亿元）"]]
    for y, (g, p1, p2, p3) in GDP.items():
        data.append([str(y), f"{g:,.2f}", f"{p1:,.2f}", f"{p2:,.2f}", f"{p3:,.2f}"])
    story.append(styled(data, [26 * mm, 38 * mm, 34 * mm, 34 * mm, 34 * mm]))
    story.append(Spacer(1, 8))
    story.append(Paragraph("注：本表按当年价格计算。", note_style))
    story.append(Spacer(1, 14))

    # 同页第二张表（检验一页多表）
    story.append(Paragraph("表2-2  居民人均可支配收入", title_style))
    story.append(Spacer(1, 4))
    data2 = [["指标", "2019", "2020", "2021", "2022", "2023"]]
    labels = ["全体居民人均可支配收入（元）", "城镇居民人均可支配收入（元）", "农村居民人均可支配收入（元）"]
    for i, lab in enumerate(labels):
        data2.append([lab] + [f"{INCOME[y][i]:,.1f}" for y in INCOME])
    story.append(styled(data2, [56 * mm, 26 * mm, 26 * mm, 26 * mm, 26 * mm, 26 * mm]))
    story.append(Spacer(1, 8))
    story.append(Paragraph("注：2019 年起为一体化住户调查口径。", note_style))

    from reportlab.platypus import PageBreak

    # ---- 第 2 页：干扰表（截面数据，没有年份维度）----
    story.append(PageBreak())
    story.append(Paragraph("表2-3  各省辖市生产总值（2023 年）", title_style))
    story.append(Spacer(1, 4))
    cities = [("郑州市", 13617.84), ("洛阳市", 5481.33), ("南阳市", 4554.29), ("许昌市", 3643.51)]
    d3 = [["省辖市", "生产总值（亿元）", "第一产业（亿元）"]]
    for c, v in cities:
        d3.append([c, f"{v:,.2f}", f"{v * 0.09:,.2f}"])
    story.append(styled(d3, [40 * mm, 45 * mm, 45 * mm]))
    story.append(Spacer(1, 10))
    story.append(Paragraph("说明：本表为 2023 年截面数据，不与时间序列表合并。", note_style))

    doc.build(story)
    return path


def make_template(path: Path) -> Path:
    wb = Workbook()
    ws = wb.active
    ws.title = "汇总"

    thin = Side(style="thin", color="BFBFBF")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)

    ws["A1"] = "河南省主要经济指标汇总表"
    ws["A1"].font = Font(bold=True, size=14)
    ws.merge_cells("A1:G1")
    ws["A1"].alignment = Alignment(horizontal="center")

    years = [2018, 2019, 2020, 2021, 2022, 2023]
    ws["A2"] = "指标"
    for i, y in enumerate(years):
        ws.cell(row=2, column=2 + i, value=y)
    for c in range(1, 8):
        cell = ws.cell(row=2, column=c)
        cell.font = Font(bold=True)
        cell.alignment = Alignment(horizontal="center")
        cell.border = border

    rows = [
        "地区生产总值（亿元）",
        "第一产业（亿元）",
        "第二产业（亿元）",
        "第三产业（亿元）",
        "居民人均可支配收入（元）",
        "城镇居民人均可支配收入（元）",
        "农村居民人均可支配收入（元）",
        "年末总人口（万人）",
    ]
    for i, label in enumerate(rows):
        r = 3 + i
        ws.cell(row=r, column=1, value=label).border = border
        for c in range(2, 8):
            cell = ws.cell(row=r, column=c)
            cell.border = border
            cell.number_format = "#,##0.00"

    # 已经填过的值：默认不能被覆盖
    ws["B3"] = 48055.86
    ws["B3"].font = Font(color="C00000")

    ws.column_dimensions["A"].width = 32
    for col in "BCDEFG":
        ws.column_dimensions[col].width = 13

    wb.save(path)
    return path


def main() -> None:
    SAMPLES.mkdir(parents=True, exist_ok=True)
    pdf = make_pdf(SAMPLES / "河南统计年鉴2024-样例.pdf")
    xlsx = make_template(SAMPLES / "指标汇总模板.xlsx")
    print(f"PDF     {pdf}")
    print(f"模板    {xlsx}")


if __name__ == "__main__":
    main()
