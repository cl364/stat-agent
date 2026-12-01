"""PDF 体检：看它到底是文字版、扫描版，还是文字版但编码坏了。

    python tools/probe_pdf.py "work/uploads/2005.pdf" --pages 1-3
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def parse_pages(text: str, total: int) -> list[int]:
    if not text:
        return list(range(1, min(total, 4) + 1))
    out: list[int] = []
    for part in text.split(","):
        part = part.strip()
        if "-" in part:
            a, b = part.split("-", 1)
            out.extend(range(int(a), int(b) + 1))
        elif part:
            out.append(int(part))
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("pdf")
    ap.add_argument("--pages", default="")
    ap.add_argument("--chars", type=int, default=160)
    args = ap.parse_args()

    import pdfplumber

    p = Path(args.pdf)
    t0 = time.time()
    with pdfplumber.open(p) as pdf:
        total = len(pdf.pages)
        print(f"文件      {p.name}  ({p.stat().st_size / 1024 / 1024:.1f} MB)")
        print(f"页数      {total}   （打开耗时 {time.time() - t0:.1f}s）")

        for no in parse_pages(args.pages, total):
            page = pdf.pages[no - 1]
            t1 = time.time()
            text = page.extract_text() or ""
            dt = time.time() - t1
            imgs = len(page.images or [])
            print(f"\n--- 第 {no} 页  尺寸 {page.width:.0f}x{page.height:.0f}  图片 {imgs} 张  "
                  f"文字 {len(text)} 字  ({dt:.2f}s) ---")
            if text:
                head = text[: args.chars].replace("\n", "⏎")
                print("  文字样本:", head)
                # 乱码体检：能否正常按中文/数字切分
                cjk = sum(1 for ch in text if "\u4e00" <= ch <= "\u9fff")
                priv = sum(1 for ch in text if "\ue000" <= ch <= "\uf8ff")
                ascii_ = sum(1 for ch in text if 32 <= ord(ch) < 127)
                print(f"  字符构成: 汉字 {cjk} / 私用区 {priv} / ASCII {ascii_} / 其他 {len(text) - cjk - priv - ascii_}")
                try:
                    page.extract_tables()
                    print("  extract_tables(): 成功")
                except Exception as e:  # noqa: BLE001
                    print("  extract_tables(): 失败", e)
            else:
                print("  没有文字层 → 扫描件，需要 OCR")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
