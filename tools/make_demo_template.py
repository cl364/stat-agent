"""造一个演示用的目标工作簿：每张表都是「城市 × 年份」。"""
from __future__ import annotations

import sys
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill

CITIES = ["郑州市", "开封市", "洛阳市", "平顶山市", "安阳市", "鹤壁市", "新乡市", "焦作市"]
YEARS = list(range(2004, 2024))

SHEETS = [
    ("01_使用说明", None),
    ("07_G1_全省生产总值", "地区生产总值"),
    ("05_R1_居民人均可支配收入", "居民人均可支配收入"),
    ("07b_各省辖市生产总值", "各省市生产总值"),
    ("05b_城镇居民收入", "城镇居民人均可支配收入"),
]


def main(out: Path) -> None:
    wb = Workbook()
    wb.remove(wb.active)
    head_fill = PatternFill("solid", fgColor="E8EEF7")
    for name, _label in SHEETS:
        ws = wb.create_sheet(name)
        if name.startswith("01"):
            ws["B2"] = "数据采集模板（演示用）"
            ws["B3"] = "窗口 2004—2023 · 18 市；每张表：行=地级市，列=年份"
            continue
        ws["A1"] = name
        ws["A1"].font = Font(bold=True, size=13)
        ws["A4"], ws["B4"] = "地级市", "序"
        for c, y in enumerate(YEARS, start=3):
            cell = ws.cell(row=4, column=c, value=y)
            cell.font = Font(bold=True)
            cell.fill = head_fill
            cell.alignment = Alignment(horizontal="center")
        for r, city in enumerate(CITIES, start=5):
            ws.cell(row=r, column=1, value=city)
            ws.cell(row=r, column=2, value=r - 4)
        ws.column_dimensions["A"].width = 14
        for i in range(3, 3 + len(YEARS)):
            ws.column_dimensions[ws.cell(row=4, column=i).column_letter].width = 9
    wb.save(out)
    print("ok", out)


if __name__ == "__main__":
    main(Path(sys.argv[1] if len(sys.argv) > 1 else "demo_template.xlsx"))
