"""验证：把扫描页渲染成图，用我们自己的 OCR 识别，看质量比 PDF 自带文字层好多少。

    python tools/probe_ocr_page.py "work/uploads/2005.pdf" --page 20 --dpi 200
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from agent.layout import to_matrix  # noqa: E402
from agent.ocr import ocr_words  # noqa: E402


def render(pdf_path: Path, page_no: int, dpi: int, out: Path) -> Path:
    import pypdfium2 as pdfium

    pdf = pdfium.PdfDocument(str(pdf_path))
    page = pdf[page_no - 1]
    bitmap = page.render(scale=dpi / 72)
    img = bitmap.to_pil()
    out.parent.mkdir(parents=True, exist_ok=True)
    img.save(out)
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("pdf")
    ap.add_argument("--page", type=int, default=20)
    ap.add_argument("--dpi", type=int, default=200)
    ap.add_argument("--rows", type=int, default=25)
    args = ap.parse_args()

    p = Path(args.pdf)
    out = Path("out") / f"probe_p{args.page}.png"
    t0 = time.time()
    img_path = render(p, args.page, args.dpi, out)
    t1 = time.time()
    print(f"渲染 p{args.page} @ {args.dpi}dpi → {img_path}  ({t1 - t0:.2f}s)")

    words = ocr_words(img_path)
    t2 = time.time()
    print(f"OCR：{len(words)} 个词，耗时 {t2 - t1:.2f}s")

    matrix = to_matrix(words)
    print(f"还原表格：{len(matrix)} 行 × {len(matrix[0]) if matrix else 0} 列")
    for row in matrix[: args.rows]:
        cells = [c for c in row if c]
        print("  " + " | ".join(cells)[:180])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
