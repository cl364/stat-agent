"""实验：把扫描页按横向切片 OCR（避免整页被压到 2500px 上限），再拼回表格。

为什么要切片：Windows OCR 对单边 >2500px 的图会拒绝/失真，整页 400dpi 是
3151x4671，只能缩到 ~1700x2500 —— 相当于把字缩小 30%。切片后每片保持原分辨率，
数字才是清晰的。
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from agent.layout import Word, to_matrix  # noqa: E402
from agent.ocr import ocr_words  # noqa: E402

MAX_DIM = 2400


def render(pdf_path: Path, page_no: int, dpi: int):
    import pypdfium2 as pdfium

    pdf = pdfium.PdfDocument(str(pdf_path))
    return pdf[page_no - 1].render(scale=dpi / 72).to_pil().convert("L")


def ocr_slices(img, overlap: int = 40):
    """按高度切成若干片分别 OCR，返回带原图坐标的词。"""
    words: list[Word] = []
    step = MAX_DIM - overlap
    tmp = Path("out") / "_slice.png"
    tmp.parent.mkdir(parents=True, exist_ok=True)
    y = 0
    while y < img.height:
        y1 = min(img.height, y + MAX_DIM)
        strip = img.crop((0, y, img.width, y1))
        strip.save(tmp)
        for w in ocr_words(tmp):
            cy = (w.top + w.bottom) / 2 + y
            # 落在重叠区的词只收一次（以片中心为准）
            if y > 0 and cy < y + overlap / 2:
                continue
            words.append(Word(text=w.text, x0=w.x0, x1=w.x1,
                              top=w.top + y, bottom=w.bottom + y))
        if y1 >= img.height:
            break
        y += step
    return words


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("pdf")
    ap.add_argument("--page", type=int, default=310)
    ap.add_argument("--dpi", type=int, default=400)
    ap.add_argument("--rows", type=int, default=16)
    args = ap.parse_args()

    img = render(Path(args.pdf), args.page, args.dpi)
    print(f"渲染 {img.size} @ {args.dpi}dpi")
    t0 = time.time()
    words = ocr_slices(img)
    print(f"切片 OCR：{len(words)} 个词，耗时 {time.time() - t0:.2f}s")

    matrix = to_matrix(words)
    print(f"还原 {len(matrix)} 行 × {len(matrix[0]) if matrix else 0} 列")
    for row in matrix[: args.rows]:
        print("  " + " | ".join(c for c in row if c)[:175])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
