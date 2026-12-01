"""实验：先在扫描页上把表格线找出来，切成单元格，再逐格 OCR。

逐格识别比整页识别好得多：每格只有几个字，OCR 不会把上一行的数字串到下一行，
也不会把 “1491.19” 认成 “149L19”。这个脚本用来验证这条路走不走得通。
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from agent.ocr import ocr_words  # noqa: E402


def render(pdf_path: Path, page_no: int, dpi: int):
    import pypdfium2 as pdfium

    pdf = pdfium.PdfDocument(str(pdf_path))
    return pdf[page_no - 1].render(scale=dpi / 72).to_pil().convert("L")


def _longest_run(mask: np.ndarray) -> np.ndarray:
    """每一行/列里最长连续 True 的长度。"""
    out = np.zeros(mask.shape[0], dtype=np.int32)
    for i, row in enumerate(mask):
        best = cur = 0
        for v in row:
            cur = cur + 1 if v else 0
            if cur > best:
                best = cur
        out[i] = best
    return out


def find_hlines(img, dark_thr: int = 120, ratio: float = 0.45) -> list[int]:
    """按“最长连续黑像素”找横线：表格线哪怕不顶满整页也能认出来。"""
    a = np.asarray(img)
    dark = a < dark_thr
    runs = _longest_run(dark)
    idx = np.where(runs > a.shape[1] * ratio)[0]
    return _group(idx)


def _group(idx: np.ndarray) -> list[int]:
    if idx.size == 0:
        return []
    groups: list[list[int]] = [[int(idx[0])]]
    for v in idx[1:]:
        if v - groups[-1][-1] <= 4:
            groups[-1].append(int(v))
        else:
            groups.append([int(v)])
    return [int(sum(g) / len(g)) for g in groups]


def bands(lines: list[int]) -> list[tuple[int, int]]:
    return [(lines[i], lines[i + 1]) for i in range(len(lines) - 1) if lines[i + 1] - lines[i] > 8]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("pdf")
    ap.add_argument("--page", type=int, default=310)
    ap.add_argument("--dpi", type=int, default=400)
    args = ap.parse_args()

    img = render(Path(args.pdf), args.page, args.dpi)
    print(f"渲染 {img.size} @ {args.dpi}dpi")

    hs = find_hlines(img)
    print(f"横线 {len(hs)} 条: {hs[:14]}")
    if len(hs) < 3:
        print("横线没找全")
        return 1

    rows = bands(hs)
    print(f"切成 {len(rows)} 个行带（每带一行表格）")

    from agent.layout import Word, to_matrix

    all_words: list[Word] = []
    tmp = Path("out") / "strip.png"
    tmp.parent.mkdir(parents=True, exist_ok=True)
    for y0, y1 in rows:
        strip = img.crop((0, y0 + 2, img.width, y1 - 2))
        if strip.height < 8:
            continue
        strip = strip.resize((strip.width * 2, strip.height * 2), 1)  # LANCZOS
        strip.save(tmp)
        try:
            words = ocr_words(tmp)
        except Exception as e:  # noqa: BLE001
            print("  OCR 失败", e)
            continue
        for w in words:
            all_words.append(Word(text=w.text, x0=w.x0 / 2, x1=w.x1 / 2,
                                  top=w.top / 2 + y0, bottom=w.bottom / 2 + y0))

    matrix = to_matrix(all_words)
    print(f"\n还原出 {len(matrix)} 行 × {len(matrix[0]) if matrix else 0} 列")
    for row in matrix[:14]:
        print("  " + " | ".join(c for c in row if c)[:170])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
