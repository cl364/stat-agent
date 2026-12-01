"""生成《张莉晗 · 作品集》PPTX（16:9，10 页）。"""
from __future__ import annotations

from pathlib import Path

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.util import Cm, Pt

WS = Path(r"C:\Users\lenovol\Documents\deepseek-harness\default-workspace\stat-agent")
SHOTS = WS / "demo" / "完整功能"
OUT = Path(r"C:\Users\lenovol\Desktop\张莉晗_作品集.pptx")

FONT = "微软雅黑"
INK = RGBColor(0x1F, 0x29, 0x37)
GREY = RGBColor(0x6B, 0x72, 0x80)
LIGHT = RGBColor(0x9A, 0xA3, 0xAF)
ACCENT = RGBColor(0x0F, 0x76, 0x6E)
SOFT = RGBColor(0xEE, 0xF6, 0xF4)
LINE = RGBColor(0xE3, 0xE8, 0xED)
WHITE = RGBColor(0xFF, 0xFF, 0xFF)

W, H = Cm(33.87), Cm(19.05)      # 16:9
M = Cm(2.3)                       # 左右边距


def text(slide, x, y, w, h, s, size=14, bold=False, color=INK, align=PP_ALIGN.LEFT,
         anchor=MSO_ANCHOR.TOP, spacing=1.15, font=FONT):
    box = slide.shapes.add_textbox(x, y, w, h)
    tf = box.text_frame
    tf.word_wrap = True
    tf.vertical_anchor = anchor
    tf.margin_left = tf.margin_right = 0
    tf.margin_top = tf.margin_bottom = 0
    lines = s.split("\n")
    for i, line in enumerate(lines):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.alignment = align
        p.line_spacing = spacing
        r = p.add_run()
        r.text = line
        r.font.size = Pt(size)
        r.font.bold = bold
        r.font.color.rgb = color
        r.font.name = font
    return box


def rect(slide, x, y, w, h, fill=None, line=None, radius=None):
    shape = slide.shapes.add_shape(
        MSO_SHAPE.ROUNDED_RECTANGLE if radius else MSO_SHAPE.RECTANGLE, x, y, w, h)
    if fill is None:
        shape.fill.background()
    else:
        shape.fill.solid()
        shape.fill.fore_color.rgb = fill
    if line is None:
        shape.line.fill.background()
    else:
        shape.line.color.rgb = line
        shape.line.width = Pt(0.75)
    shape.shadow.inherit = False
    style = shape._element.find('{http://schemas.openxmlformats.org/presentationml/2006/main}style')
    if style is not None:
        shape._element.remove(style)
    if radius:
        shape.adjustments[0] = 0.06
    return shape


def slide(prs, title, kicker="", page=None):
    s = prs.slides.add_slide(prs.slide_layouts[6])
    # 顶部：编号 + 标题
    y = Cm(1.5)
    if kicker:
        text(s, M, y - Cm(0.9), Cm(20), Cm(0.8), kicker, 10, False, LIGHT)
    text(s, M, y, Cm(26), Cm(1.4), title, 26, True, INK)
    rect(s, M, y + Cm(1.55), Cm(2.2), Cm(0.14), ACCENT)
    if page is not None:
        text(s, W - M - Cm(3), H - Cm(1.15), Cm(3), Cm(0.7), f"{page:02d}",
             10, True, LIGHT, PP_ALIGN.RIGHT)
        text(s, M, H - Cm(1.15), Cm(14), Cm(0.7), "张莉晗 · 作品集", 9, False, LIGHT)
    return s


def bullets(slide, x, y, w, items, size=13, gap=Cm(0.95), title_size=13.5):
    """items: [(小标题, 正文)]"""
    cy = y
    for head, body in items:
        rect(slide, x, cy + Cm(0.16), Cm(0.16), Cm(0.16), ACCENT)
        tb = slide.shapes.add_textbox(x + Cm(0.55), cy - Cm(0.05), w - Cm(0.55), Cm(2.4))
        tf = tb.text_frame
        tf.word_wrap = True
        tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0
        p = tf.paragraphs[0]
        p.line_spacing = 1.35
        if head:
            r = p.add_run()
            r.text = head + "　"
            r.font.size = Pt(title_size)
            r.font.bold = True
            r.font.color.rgb = INK
            r.font.name = FONT
        r2 = p.add_run()
        r2.text = body
        r2.font.size = Pt(size)
        r2.font.color.rgb = RGBColor(0x37, 0x41, 0x51)
        r2.font.name = FONT
        n_lines = max(1, int(len(head + body) / (w.cm / 0.52)) + 1)
        cy += gap + Cm(0.52) * (n_lines - 1)
    return cy


def kpi_row(slide, y, items, w_each=Cm(6.6), gap=Cm(0.7), h=Cm(2.75)):
    x = M
    for big, small in items:
        rect(slide, x, y, w_each, h, SOFT, None, radius=True)
        text(slide, x + Cm(0.55), y + Cm(0.42), w_each - Cm(1), Cm(1.0), big, 20, True, ACCENT)
        text(slide, x + Cm(0.55), y + Cm(1.45), w_each - Cm(1), Cm(1.1), small, 9, False, GREY)
        x += w_each + gap


def picture(slide, path, x, y, w, caption=""):
    if not path.exists():
        return
    pic = slide.shapes.add_picture(str(path), x, y, width=w)
    if caption:
        text(slide, x, y + pic.height + Cm(0.22), w, Cm(0.7), caption, 9, False, GREY)


def main() -> None:
    prs = Presentation()
    prs.slide_width, prs.slide_height = W, H

    # ---------- 1 封面 ----------
    s = prs.slides.add_slide(prs.slide_layouts[6])
    rect(s, 0, 0, W, H, RGBColor(0xFA, 0xFC, 0xFC))
    rect(s, 0, 0, Cm(0.5), H, ACCENT)
    text(s, Cm(3.2), Cm(3.4), Cm(24), Cm(1), "P O R T F O L I O", 12, False, LIGHT)
    text(s, Cm(3.2), Cm(4.4), Cm(24), Cm(3), "作 品 集", 54, True, INK)
    text(s, Cm(3.2), Cm(8.2), Cm(24), Cm(1), "数据 · 文档智能 · AI 应用", 16, False, ACCENT)
    rect(s, Cm(3.2), Cm(9.6), Cm(11), Cm(0.12), ACCENT)
    text(s, Cm(3.2), Cm(10.4), Cm(24), Cm(1.2), "张莉晗", 32, True, INK)
    text(s, Cm(3.2), Cm(11.9), Cm(26), Cm(1), "求职意向：AI 应用工程师　·　郑州升达经贸管理学院 · 大数据管理与应用 · 2027 届",
         12, False, GREY)
    text(s, Cm(3.2), Cm(12.8), Cm(26), Cm(1), "(+86) 173 6593 5097　|　17365935097@163.com",
         12, False, GREY)
    text(s, Cm(3.2), Cm(13.7), Cm(26), Cm(1), "线上简历　https://cl364.github.io/zhang-lihan-resume/",
         12, False, GREY)
    text(s, Cm(3.2), Cm(16.6), Cm(26), Cm(1), "三个项目　｜　七千行代码　｜　全部可交付",
         11, False, LIGHT)

    # ---------- 2 概览 ----------
    s = slide(prs, "三个项目，一个共同点", "01　概览", 2)
    text(s, M, Cm(4.6), Cm(29), Cm(2.4),
         "我习惯把「一个具体、枯燥、但真实的痛点」做成能跑起来的东西——\n"
         "抄年鉴数字、预测股价、把简历放到网上，三件事都被我推到了「能交付」。",
         15, False, RGBColor(0x37, 0x41, 0x51), spacing=1.5)

    rows = [
        ("01", "统计年鉴智能填报系统（Document AI）", "≈7,100 行　·　40 单测 + 22 接口全绿"),
        ("02", "A 股行情数据分析与可视化", "ARIMA + LSTM　·　9 个接口　·　误差 < 1.2%"),
        ("03", "AI 全栈开发实践（Claude Code × DeepSeek）", "个人简历站已上线　·　GitHub Pages"),
    ]
    y = Cm(8.6)
    for no, name, meta in rows:
        rect(s, M, y, Cm(29.2), Cm(2.5), WHITE, LINE, radius=True)
        text(s, M + Cm(0.8), y + Cm(0.62), Cm(1.6), Cm(1.2), no, 22, True, ACCENT)
        text(s, M + Cm(2.6), y + Cm(0.5), Cm(17), Cm(1), name, 15, True, INK)
        text(s, M + Cm(2.6), y + Cm(1.35), Cm(20), Cm(0.9), meta, 10.5, False, GREY)
        y += Cm(2.85)

    # ---------- 3 项目一：问题 ----------
    s = slide(prs, "统计年鉴智能填报系统（Document AI）", "02　项目一　·　2026.06 — 2026.07　·　独立开发", 3)
    text(s, M, Cm(4.4), Cm(12.4), Cm(1), "要解决的问题", 15, True, ACCENT)
    text(s, M, Cm(5.6), Cm(12.4), Cm(7),
         "年鉴数据是「地区 × 年份」的二维表：18 个地级市、21 个年份、上百个指标。"
         "这些数字躺在扫描版 PDF 里，要进到一个排好版式的 Excel 模板，只能一格一格手抄。\n\n"
         "一个指标 378 个数字，抄完还要核对，往往一上午就没了。",
         13.5, False, RGBColor(0x37, 0x41, 0x51), spacing=1.45)
    text(s, M, Cm(13.2), Cm(12.4), Cm(1), "我的目标", 15, True, ACCENT)
    text(s, M, Cm(14.4), Cm(12.4), Cm(3),
         "把扫描页拖进去 → 自动还原成表格 → 按城市名对行、年份对列写回模板，"
         "并且每个数字都能查到来自哪一页。",
         13.5, False, RGBColor(0x37, 0x41, 0x51), spacing=1.45)
    picture(s, SHOTS / "1_主界面.png", Cm(16.2), Cm(4.6), Cm(15.4), "真实界面：左边拖文件，右边按来源分组列出还原出的表")

    # ---------- 4 项目一：系统架构 ----------
    s = slide(prs, "整条链路在本机完成：不联网、不调云端 API", "02　项目一　·　系统怎么跑", 4)
    steps = [
        ("①", "判质量", "0–1 质量分（汉字占比 / 常用字覆盖 / 中英混杂）\n< 0.45 转 OCR"),
        ("②", "认字", "PP-OCR（onnxruntime）本地推理\n系统 OCR 把 1116.33 读成 111633，弃用"),
        ("③", "还原表", "数字锚点定列 + 表头堆叠 + 单位传播\n合并单元格 / 无线框 / 双语表头"),
        ("④", "对实体", "顺序约束 + 相似度打分\n自动纠正地名、剔除噪声行"),
        ("⑤", "写回", "城市名对行、年份对列\n多源冲突消解 + 逐格记录来源页码"),
    ]
    x = M
    bw, gap = Cm(5.3), Cm(0.62)
    for no, head, body in steps:
        rect(s, x, Cm(4.8), bw, Cm(6.2), WHITE, LINE, radius=True)
        text(s, x + Cm(0.55), Cm(5.25), Cm(1.2), Cm(1), no, 20, True, ACCENT)
        text(s, x + Cm(0.55), Cm(6.5), bw - Cm(1.1), Cm(1), head, 14.5, True, INK)
        text(s, x + Cm(0.55), Cm(7.6), bw - Cm(1.1), Cm(4), body, 9.5, False, GREY, spacing=1.35)
        x += bw + gap
    text(s, M, Cm(12.9), Cm(29), Cm(1.2),
         "关键判断：数字必须可复现、可逐格溯源 —— 所以数字抽取交给 OCR + 规则，不引入概率模型。",
         13, True, ACCENT)

    # ---------- 5 项目一：三个技术点 ----------
    s = slide(prs, "三个关键设计", "02　项目一　·　技术细节", 5)
    cards = [
        ("质量门控", "有些 PDF 带文字层，但那是厂商用劣质 OCR 生成的，满是乱码——直接读比不读更糟。\n"
                     "给每页打 0–1 质量分，低于 0.45 才走 OCR。722 页年鉴里质量 0.14 的那几页被正确识别出来重识别。"),
        ("数字锚定的表格还原", "通用表格模型依赖框线，年鉴偏偏常常没框线。\n"
                               "换个思路：数字的排列本身就是信号——把数字中心点聚类成列，列左边那片文字自然就是行标签。"),
        ("地名自纠正", "OCR 最容易抠错地名：鹤璧、正顶山、开市、三门映市。这些行名对不上模板，导入时就静默少几行。\n"
                       "用「顺序约束 + 相似度」对齐，实在认不出就整行丢弃，不让脏数据混进结果。"),
    ]
    x = M
    cw, gap = Cm(9.5), Cm(0.75)
    for head, body in cards:
        rect(s, x, Cm(4.7), cw, Cm(6.9), WHITE, LINE, radius=True)
        rect(s, x, Cm(4.7), Cm(0.18), Cm(6.9), ACCENT)
        text(s, x + Cm(0.7), Cm(5.3), cw - Cm(1.3), Cm(1.2), head, 15, True, INK)
        text(s, x + Cm(0.7), Cm(6.9), cw - Cm(1.3), Cm(7), body, 11, False,
             RGBColor(0x37, 0x41, 0x51), spacing=1.45)
        x += cw + gap
    text(s, M, Cm(12.6), Cm(29), Cm(1.4),
         "→ 结果：地名纠正让一次批量导入的有效数据格从 179 提到 195（+9%），18 个市全部命中模板行。",
         13, True, ACCENT)

    # ---------- 6 项目一：界面 ----------
    s = slide(prs, "界面：预演 —— 写之前先算一遍", "02　项目一　·　真实截图", 6)
    picture(s, SHOTS / "3_预演.png", M, Cm(4.6), Cm(14.1),
            "批量写入前点「预演」，不下载文件，先算出每张表会写多少格、为什么是 0")
    picture(s, SHOTS / "6_填进模板.png", M + Cm(15.0), Cm(4.6), Cm(14.1),
            "按模板结构铺开的汇总视图：绿格已填、红格未找到，点格子可看来源页码")

    # ---------- 7 项目一：结果 ----------
    s = slide(prs, "结果：可量化、可验证", "02　项目一　·　成果", 7)
    kpi_row(s, Cm(4.6), [
        ("≈7,100", "行代码 · 后端 15 个模块"),
        ("18 × 21", "378 个观测，逐格核对全部命中"),
        ("+9%", "导入有效格 179 → 195"),
        ("0.2s", "删除文件 / 切表：170 秒 → 0.2 秒"),
    ])
    items = [
        ("多源冲突消解：", "同一指标多版本年鉴按 latest / first / skip 取值，每格记录来源文件 + 页码，可人工覆盖。"),
        ("性能工程：", "抽取结果两级缓存（内存 + 磁盘，带版本号失效）；重启后首次分析 0.3 秒。"),
        ("质量保障：", "40 项单元测试 + 22 项 HTTP 接口回归测试，全绿后随版本交付。"),
        ("部署形态：", "本地离线、双击启动、零 API 成本，数据不出本机。"),
    ]
    bullets(s, M, Cm(8.6), Cm(29), items, size=12.5, gap=Cm(1.3))

    # ---------- 8 项目二 ----------
    s = slide(prs, "A 股行情数据分析与可视化", "03　项目二　·　2026.08 — 2026.09　·　独立开发", 8)
    kpi_row(s, Cm(4.4), [
        ("5 × 485", "只 A 股 · 485 个交易日"),
        ("1.2%", "ARIMA 预测误差（RMSE 0.12 元）"),
        ("9", "个 RESTful 接口"),
        ("10", "个 ECharts 图表"),
    ])
    items = [
        ("数据管道：", "AKShare 抓取 → 3σ 法则修复异常值 → Z-Score 标准化 → 输出数据质量报告，全流程可复现。"),
        ("建模：", "ARIMA（ADF 检验 + AIC 网格搜索自动定阶）与 LSTM（滑窗 20、2 层 64 隐单元）做收盘价预测，孤立森林做多维量价异常检测。"),
        ("可视化：", "K 线 + 成交量、相关性热力图、异常 Top10、趋势均线、模型误差对比，100% 自适应布局，选股整屏联动刷新。"),
        ("收获：", "模型精度不是终点，把结果讲清楚才是——图表比模型迭代花的时间更多。"),
    ]
    bullets(s, M, Cm(8.6), Cm(29), items, size=12.5, gap=Cm(1.5))

    # ---------- 9 项目三 ----------
    s = slide(prs, "AI 全栈开发实践：Claude Code × DeepSeek", "04　项目三　·　2026.05 — 2026.06　·　独立开发", 9)
    text(s, M, Cm(4.5), Cm(17), Cm(1), "做了什么", 15, True, ACCENT)
    items = [
        ("模型接入：", "在 Claude Code 编程框架中接入 DeepSeek，打通「模型 API — 编程 Agent — 工程实践」全链路。"),
        ("全流程交付：", "借助 AI 完成需求分析、视觉与交互设计、编码实现、版本管理与线上部署。"),
        ("成果：", "个人简历网站已上线（GitHub Pages），含主题化视觉系统、响应式布局与滚动动效。"),
    ]
    bullets(s, M, Cm(5.7), Cm(16.0), items, size=12.5, gap=Cm(1.55))
    rect(s, M, Cm(13.2), Cm(16.0), Cm(2.4), SOFT, None, radius=True)
    text(s, M + Cm(0.7), Cm(13.7), Cm(16), Cm(1.6),
         "我的原则：结构和取舍自己定，重复劳动交给 AI；\n生成的东西必须自己读一遍、跑一遍、测得出来。",
         12, True, ACCENT, spacing=1.35)
    picture(s, WS / "demo" / "简历网站.png", Cm(19.4), Cm(4.5), Cm(11.9),
            "线上简历（GitHub Pages）：cl364.github.io/zhang-lihan-resume")

    # ---------- 10 结尾 ----------
    s = prs.slides.add_slide(prs.slide_layouts[6])
    rect(s, 0, 0, W, H, RGBColor(0xFA, 0xFC, 0xFC))
    rect(s, 0, 0, Cm(0.5), H, ACCENT)
    text(s, Cm(3.2), Cm(4.2), Cm(28), Cm(1), "写在最后", 13, False, LIGHT)
    text(s, Cm(3.2), Cm(5.4), Cm(27), Cm(4),
         "这三个项目有一个共同点：起点都是一件「具体到有点枯燥」的事。\n"
         "我享受的是把它从「能不能做」推到「能不能用得顺手」的过程。",
         20, False, INK, spacing=1.6)
    text(s, Cm(3.2), Cm(11.2), Cm(27), Cm(3),
         "如果只能留一句话：\n我做过的东西都能跑，而且我能说清楚它为什么这么设计。",
         22, True, ACCENT, spacing=1.6)
    text(s, Cm(3.2), Cm(16.2), Cm(27), Cm(1),
         "张莉晗　|　(+86) 173 6593 5097　|　17365935097@163.com", 11, False, GREY)

    prs.save(OUT)
    print("saved", OUT)


if __name__ == "__main__":
    main()
