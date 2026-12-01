"""造「扫描版年鉴」测试件：一页图片型 PDF + 一页带坏文字层的 PDF。

真实场景（用户的 2005 年鉴）：整本书是扫描图，生产方又在上面压了一层很差的
OCR 文字，导致 pdfplumber 读出来是乱码。这两个文件就是用来回归这条链路的：
  * 无文字层 → 必须走图像 OCR
  * 有文字层但质量差 → 必须判定不可信，同样走 OCR
"""
from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

SAMPLES = Path(__file__).resolve().parent.parent / "samples"
DPI = 150

TABLE1 = [  # 年份为列（真实年鉴常态）
    ["表2-1  全省生产总值"],
    ["指标", "1990", "2000", "2003", "2004"],
    ["地区生产总值（亿元）", "934.65", "5137.66", "6867.67", "8553.79"],
    ["第一产业（亿元）", "325.27", "1161.47", "1257.16", "1647.08"],
    ["第二产业（亿元）", "331.85", "2411.34", "3524.79", "4431.36"],
    ["第三产业（亿元）", "277.53", "1564.85", "2085.72", "2475.35"],
]

TABLE2 = [  # 截面表：表里没有年份，年份只能从上下文推
    ["表2-3  各省辖市生产总值"],
    ["省辖市", "生产总值（亿元）", "第一产业（亿元）"],
    ["郑州市", "1286.30", "89.20"],
    ["洛阳市", "712.55", "61.35"],
    ["南阳市", "641.18", "155.42"],
]

COL_X = {
    "t1": [40, 330, 560, 790, 1010],
    "t2": [40, 430, 800],
}
PAGE_W, PAGE_H = 1180, 430


def _font(size: int):
    for name in ("msyh.ttc", "simsun.ttc", "simhei.ttf"):
        p = Path("C:/Windows/Fonts") / name
        if p.exists():
            return ImageFont.truetype(str(p), size)
    return ImageFont.load_default()


def _page(table: list[list[str]], cols: list[int]) -> Image.Image:
    w, h = PAGE_W, PAGE_H
    img = Image.new("RGB", (w, h), "white")
    d = ImageDraw.Draw(img)
    title_font = _font(30)
    cell_font = _font(24)

    d.text((cols[0], 22), table[0][0], font=title_font, fill="black")
    y = 88
    for row in table[1:]:
        for i, cell in enumerate(row):
            if i >= len(cols):
                break
            d.text((cols[i], y), cell, font=cell_font, fill="black")
        y += 56
    n_rows = len(table)
    bottom = 82 + (n_rows - 1) * 56 + 50
    for i in range(n_rows):
        yy = 82 + i * 56
        d.line([(cols[0] - 4, yy), (w - 40, yy)], fill=(120, 120, 120), width=1)
    d.line([(cols[0] - 4, bottom), (w - 40, bottom)], fill=(120, 120, 120), width=1)
    for x in (cols[0] - 4, w - 40):
        d.line([(x, 82), (x, bottom)], fill=(120, 120, 120), width=1)
    return img


def make_image_only_pdf(path: Path) -> Path:
    """纯图片 PDF（没有任何文字层）—— 和扫描件一模一样。"""
    pages = [_page(TABLE1, COL_X["t1"]), _page(TABLE2, COL_X["t2"])]
    pages[0].save(path, save_all=True, append_images=pages[1:], resolution=DPI)
    return path


GARBAGE = [
    "Abo ve D哈sign 的ed s此加dustri ai Ente rp ri seS (2(X抖)",
    "11一10 全部国有及规模以上工业企业分行业单位数、 增加值 (2仪M 年)",
    "Num倒 Item of S性e O叩巧",
]


def make_bad_text_pdf(path: Path) -> Path:
    """图片 + 一层看不见的坏文字（模拟厂商用劣质 OCR 压出来的文字层）。"""
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas

    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.cidfonts import UnicodeCIDFont

    try:
        pdfmetrics.getFont("STSong-Light")
    except Exception:
        pdfmetrics.registerFont(UnicodeCIDFont("STSong-Light"))

    tmp = SAMPLES / "_bad_page.png"
    _page(TABLE1, COL_X["t1"]).save(tmp)

    c = canvas.Canvas(str(path), pagesize=A4)
    c.drawImage(str(tmp), 30, A4[1] - PAGE_H * 72 / DPI - 40,
                width=PAGE_W * 72 / DPI, height=PAGE_H * 72 / DPI)
    # 白色文字：pdftotext / pdfplumber 能读到，但人眼看不见
    c.setFillColorRGB(1, 1, 1)
    c.setFont("STSong-Light", 9)
    y = A4[1] - 60
    for line in GARBAGE:
        c.drawString(45, y, line)
        y -= 12
    c.showPage()
    c.save()
    tmp.unlink(missing_ok=True)
    return path


def main() -> None:
    SAMPLES.mkdir(parents=True, exist_ok=True)
    a = make_image_only_pdf(SAMPLES / "扫描年鉴-无文字层.pdf")
    b = make_bad_text_pdf(SAMPLES / "扫描年鉴-坏文字层.pdf")
    print(f"无文字层  {a}")
    print(f"坏文字层  {b}")


if __name__ == "__main__":
    main()
