"""实验：单独裁一个数字格，放大后 OCR，看 Windows OCR 能不能认对小数点和数字。

整页/整条带识别时数字会被吞（1116.33 → 111633），这里验证“放大单格”是否可救。
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from agent.ocr import ocr_words  # noqa: E402
from probe_slices import ocr_slices, render  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("pdf")
    ap.add_argument("--page", type=int, default=310)
    ap.add_argument("--dpi", type=int, default=400)
    ap.add_argument("--hint", default="111")
    args = ap.parse_args()

    img = render(Path(args.pdf), args.page, args.dpi)
    words = ocr_slices(img)
    target = next((w for w in words if w.text.startswith(args.hint)), None)
    if not target:
        print("没找到提示词，打印前 20 个数字词：")
        for w in [x for x in words if x.text[:1].isdigit()][:20]:
            print("  ", repr(w.text), round(w.x0), round(w.top), round(w.x1 - w.x0), round(w.bottom - w.top))
        return 0

    print(f"目标词 {target.text!r}  bbox x={target.x0:.0f}..{target.x1:.0f} y={target.top:.0f}..{target.bottom:.0f}")
    tmp = Path("out") / "_cell.png"
    tmp.parent.mkdir(parents=True, exist_ok=True)

    for pad, scale in ((3, 2), (4, 3), (6, 4), (8, 6)):
        box = (max(0, target.x0 - pad), max(0, target.top - pad),
               min(img.width, target.x1 + pad), min(img.height, target.bottom + pad))
        crop = img.crop(box)
        if scale != 1:
            crop = crop.resize((crop.width * scale, crop.height * scale), 1)
        crop.save(tmp)
        try:
            got = "".join(w.text for w in ocr_words(tmp))
        except Exception as e:  # noqa: BLE001
            got = f"<{type(e).__name__}>"
        print(f"  pad={pad} scale={scale}x  →  {got!r}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
