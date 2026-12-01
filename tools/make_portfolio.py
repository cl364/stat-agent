"""生成《张莉晗 · 作品集》DOCX。"""
from __future__ import annotations

from pathlib import Path

from docx import Document
from docx.enum.section import WD_SECTION
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_LINE_SPACING
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import nsdecls, qn
from docx.shared import Cm, Pt, RGBColor

WS = Path(r"C:\Users\lenovol\Documents\deepseek-harness\default-workspace\stat-agent")
SHOTS = WS / "demo" / "完整功能"
OUT = Path(r"C:\Users\lenovol\Desktop\张莉晗_作品集.docx")

INK = RGBColor(0x1F, 0x29, 0x37)
GREY = RGBColor(0x6B, 0x72, 0x80)
ACCENT = RGBColor(0x0F, 0x76, 0x6E)
ACCENT_HEX = "0F766E"
SOFT_HEX = "EEF6F4"
HEAD_FONT = "微软雅黑"
BODY_FONT = "微软雅黑"


def set_run(run, size=10.5, bold=False, color=INK, font=BODY_FONT, italic=False):
    run.font.size = Pt(size)
    run.font.bold = bold
    run.font.italic = italic
    run.font.color.rgb = color
    run.font.name = font
    run._element.rPr.rFonts.set(qn("w:eastAsia"), font)
    return run


def para(doc, text="", size=10.5, bold=False, color=INK, align=None, space_before=0,
         space_after=4, line=1.55, font=BODY_FONT, indent_first=False):
    p = doc.add_paragraph()
    pf = p.paragraph_format
    pf.space_before = Pt(space_before)
    pf.space_after = Pt(space_after)
    pf.line_spacing = line
    if align is not None:
        p.alignment = align
    if indent_first:
        pf.first_line_indent = Cm(0.74)
    if text:
        set_run(p.add_run(text), size, bold, color, font)
    return p


def shade(el, hex_fill):
    xml = '<w:shd {} w:val="clear" w:fill="{}"/>'.format(nsdecls("w"), hex_fill)
    el.append(parse_xml(xml))


def bottom_rule(p, color=ACCENT_HEX, size=8):
    pPr = p._p.get_or_add_pPr()
    borders = OxmlElement("w:pBdr")
    bottom = OxmlElement("w:bottom")
    bottom.set(qn("w:val"), "single")
    bottom.set(qn("w:sz"), str(size))
    bottom.set(qn("w:space"), "4")
    bottom.set(qn("w:color"), color)
    borders.append(bottom)
    pPr.append(borders)


def chapter(doc, no, title, subtitle="", pb=False):
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(0 if pb else 20)
    p.paragraph_format.space_after = Pt(2)
    if pb:
        p.paragraph_format.page_break_before = True
    set_run(p.add_run(f"{no}  "), 17, True, ACCENT)
    set_run(p.add_run(title), 17, True, INK)
    if subtitle:
        sp = doc.add_paragraph()
        sp.paragraph_format.space_after = Pt(8)
        set_run(sp.add_run(subtitle), 10, False, GREY)
        bottom_rule(sp)
    else:
        bottom_rule(p)
    return p


def h2(doc, text, space_before=12, pb=False):
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(0 if pb else space_before)
    p.paragraph_format.space_after = Pt(4)
    if pb:
        p.paragraph_format.page_break_before = True
    set_run(p.add_run("▍ "), 11.5, True, ACCENT)
    set_run(p.add_run(text), 12.5, True, INK)
    return p


def bullet(doc, title, text, size=10.5):
    p = doc.add_paragraph()
    pf = p.paragraph_format
    pf.left_indent = Cm(0.5)
    pf.first_line_indent = Cm(-0.5)
    pf.space_after = Pt(4)
    pf.line_spacing = 1.55
    set_run(p.add_run("· "), size, True, ACCENT)
    if title:
        set_run(p.add_run(title), size, True, INK)
    set_run(p.add_run(text), size, False, INK)
    return p


def table(doc, header, rows, widths, header_fill=SOFT_HEX, size=9.5):
    t = doc.add_table(rows=1, cols=len(header))
    t.style = "Table Grid"
    t.alignment = WD_TABLE_ALIGNMENT.CENTER
    t.autofit = False
    # 单元格不跨页断开
    for row in t.rows:
        trPr = row._tr.get_or_add_trPr()
        cant = OxmlElement("w:cantSplit")
        trPr.append(cant)
    # 跨页时重复表头
    first_trPr = t.rows[0]._tr.get_or_add_trPr()
    first_trPr.append(OxmlElement("w:tblHeader"))
    for i, (cell, w) in enumerate(zip(t.rows[0].cells, widths)):
        cell.width = Cm(w)
        shade(cell._tc.get_or_add_tcPr(), header_fill)
        p = cell.paragraphs[0]
        p.paragraph_format.space_after = Pt(2)
        p.paragraph_format.space_before = Pt(2)
        set_run(p.add_run(header[i]), size, True, ACCENT)
    for r in rows:
        cells = t.add_row().cells
        trPr = t.rows[-1]._tr.get_or_add_trPr()
        trPr.append(OxmlElement("w:cantSplit"))
        for i, (cell, w) in enumerate(zip(cells, widths)):
            cell.width = Cm(w)
            p = cell.paragraphs[0]
            p.paragraph_format.space_after = Pt(2)
            p.paragraph_format.space_before = Pt(2)
            set_run(p.add_run(str(r[i])), size, False, INK)
    return t


def picture(doc, path: Path, width_cm=15.4, caption=""):
    if not path.exists():
        return
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.space_before = Pt(6)
    p.paragraph_format.space_after = Pt(2)
    p.add_run().add_picture(str(path), width=Cm(width_cm))
    if caption:
        c = doc.add_paragraph()
        c.alignment = WD_ALIGN_PARAGRAPH.CENTER
        c.paragraph_format.space_after = Pt(10)
        set_run(c.add_run(caption), 8.5, False, GREY)


def add_page_number_footer(section):
    p = section.footer.paragraphs[0]
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.space_before = Pt(0)
    p.paragraph_format.space_after = Pt(0)
    set_run(p.add_run("张莉晗 · 作品集　·　"), 8, False, GREY)
    run = p.add_run()
    set_run(run, 8, False, GREY)
    begin = OxmlElement("w:fldChar")
    begin.set(qn("w:fldCharType"), "begin")
    instr = OxmlElement("w:instrText")
    instr.set(qn("xml:space"), "preserve")
    instr.text = " PAGE "
    end = OxmlElement("w:fldChar")
    end.set(qn("w:fldCharType"), "end")
    run._r.append(begin)
    run._r.append(instr)
    run._r.append(end)


def main() -> None:
    doc = Document()
    sec = doc.sections[0]
    sec.page_width, sec.page_height = Cm(21), Cm(29.7)
    sec.top_margin = Cm(2.0)
    sec.bottom_margin = Cm(1.9)
    sec.left_margin = Cm(2.4)
    sec.right_margin = Cm(2.4)

    style = doc.styles["Normal"]
    style.font.name = BODY_FONT
    style.font.size = Pt(10.5)
    style.element.rPr.rFonts.set(qn("w:eastAsia"), BODY_FONT)

    # ---------------- 封面 ----------------
    for _ in range(3):
        para(doc, "", space_after=0)

    p = doc.add_paragraph()
    p.paragraph_format.space_after = Pt(2)
    set_run(p.add_run("P O R T F O L I O"), 11, False, GREY)

    p = doc.add_paragraph()
    p.paragraph_format.space_after = Pt(4)
    set_run(p.add_run("作 品 集"), 40, True, INK)

    p = doc.add_paragraph()
    p.paragraph_format.space_after = Pt(2)
    set_run(p.add_run("数据 · 文档智能 · AI 应用"), 13, False, ACCENT)

    p = doc.add_paragraph()
    p.paragraph_format.space_after = Pt(26)
    bottom_rule(p, size=14)

    p = doc.add_paragraph()
    p.paragraph_format.space_after = Pt(2)
    set_run(p.add_run("张莉晗"), 22, True, INK)
    set_run(p.add_run("　｜　求职意向：AI 应用工程师"), 11, False, GREY)

    para(doc, "郑州升达经贸管理学院 · 大数据管理与应用 · 2027 届　|　GPA 3.40/4.0（TOP 20%）",
         9.5, False, GREY, space_after=2)
    para(doc, "(+86) 173 6593 5097　|　17365935097@163.com", 9.5, False, GREY, space_after=2)
    para(doc, "线上简历：https://cl364.github.io/zhang-lihan-resume/", 9.5, False, GREY, space_after=2)

    para(doc, "", space_after=60)
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(40)
    set_run(p.add_run("三 个 项 目 ｜ 七 千 行 代 码 ｜ 全 部 可 交 付"), 9, False, GREY,
            font=HEAD_FONT)

    # ---------------- 目录 + 概览 ----------------
    chapter(doc, "01", "概览", "About", pb=True)

    para(doc, "我是大数据管理与应用专业的大三学生，习惯把「一个具体、枯燥、但真实的痛点」做成能跑起来的东西。",
         10.5, indent_first=True, space_after=6)
    para(doc, "这份作品集收录了三个完整项目：一个是把统计年鉴扫描页自动搬进 Excel 的文档智能系统，"
              "一个是 A 股行情的数据分析与可视化，一个是基于 AI 编程框架的全栈交付实践。"
              "三者共同回答一个问题——我能不能独立把想法做成可用、可测、可交付的产品。",
         10.5, indent_first=True, space_after=12)

    h2(doc, "项目速览")
    table(
        doc,
        ["项目", "角色", "技术关键词", "交付结果"],
        [
            ["01 统计年鉴智能填报系统（Document AI）", "独立开发", "OCR / 表格还原 / 实体对齐", "≈7,100 行，40 单测 + 22 接口测试全绿"],
            ["02 A 股行情数据分析与可视化", "独立开发", "AKShare / ARIMA / LSTM / Flask / ECharts", "9 个接口 + 10 个图表，误差 < 1.2%"],
            ["03 AI 全栈开发实践", "独立开发", "Claude Code / DeepSeek / GitHub Pages", "个人简历站已上线"],
        ],
        widths=[5.6, 2.0, 4.6, 4.6],
    )

    para(doc, "", space_after=10)
    h2(doc, "目录")
    for line in [
        "01　概览",
        "02　统计年鉴智能填报系统（Document AI）　—— 重点作品",
        "03　A 股行情数据分析与可视化",
        "04　AI 全栈开发实践：Claude Code × DeepSeek",
        "05　实习经历 · 技能与工具",
    ]:
        para(doc, line, 10, False, GREY, space_after=3)

    # ---------------- 项目一 ----------------
    chapter(doc, "02", "统计年鉴智能填报系统（Document AI）", pb=True,
            subtitle="2026.06 — 2026.07　｜　独立开发　｜　Python · PP-OCR · pdfplumber · openpyxl · 原生 JS")

    h2(doc, "2.1　要解决的问题", space_before=6)
    para(doc, "统计年鉴里的数据是「地区 × 年份」的二维表：18 个地级市、21 个年份、上百个指标。"
              "这些数字躺在扫描版 PDF 里，要进到一个已经排好版式的 Excel 模板里，"
              "只能一格一格手抄。一个指标 378 个数字，抄完还要核对，往往一上午就没了。",
         10.5, indent_first=True, space_after=6)
    para(doc, "我的目标很具体：把扫描页拖进去，自动还原成表格，再按「城市名对行、年份对列」写回模板，"
              "并且每一个数字都能查到它来自哪一页。",
         10.5, indent_first=True, space_after=8)

    h2(doc, "2.2　系统怎么跑")
    para(doc, "整条链路在本地完成，不联网、不调任何云端 API：", 10.5, space_after=6)
    table(
        doc,
        ["环节", "做什么", "关键设计"],
        [
            ["① 判质量", "判断 PDF 的文字层能不能信", "0–1 质量分（汉字占比 / 常用字覆盖 / 中英混杂），< 0.45 转 OCR"],
            ["② 认字", "扫描页渲染 + OCR", "PP-OCR（onnxruntime）本地推理；系统 OCR 会把 1116.33 读成 111633，直接弃用"],
            ["③ 还原表", "把文字块拼回二维表", "数字锚点定列 + 表头堆叠 + 单位传播，应对合并单元格/无线框/双语表头"],
            ["④ 对实体", "把 OCR 出来的行名对齐标准地名", "顺序约束 + 相似度打分，自动纠正并剔除噪声行"],
            ["⑤ 写回", "按城市名对行、年份对列写进 Excel", "多源冲突按 latest/first/skip 消解，逐格记录来源文件与页码"],
        ],
        widths=[2.0, 5.4, 9.4],
    )

    h2(doc, "2.3　三个关键技术点")
    bullet(doc, "质量门控：",
           "不是所有 PDF 都该 OCR。有些年鉴带文字层，但那是厂商用劣质 OCR 生成的，"
           "满是乱码——直接读比不读更糟。我给每页打一个 0–1 的质量分，低于 0.45 才走 OCR。"
           "实测一本 712 页的年鉴里，质量只有 0.14 的页面被正确识别出来重新识别。")
    bullet(doc, "数字锚定的表格还原：",
           "通用表格模型依赖框线，年鉴偏偏经常没框线。我换了个思路：数字的排列本身就是最可靠的信号——"
           "先把数字单元格的中心点聚类成列，列左边那片文字自然就是行标签。"
           "再加表头堆叠与单位传播，合并单元格、双语表头都能吃下。")
    bullet(doc, "地名自纠正：",
           "OCR 最容易把地名抠错：鹤璧、正顶山、开市、三门映市。这些行名对不上模板，"
           "导入时就静默少几行。我用「顺序约束 + 相似度」做对齐——年鉴的城市顺序是固定的，"
           "错了的字靠相似度补，实在认不出就整行丢弃，不让脏数据混进结果。"
           "这一项把一次批量导入的有效数据格从 179 提到 195（+9%），18 个市全部命中。")

    h2(doc, "2.4　界面", space_before=14)
    picture(doc, SHOTS / "1_主界面.png", 15.4,
            "图 1　按来源文件分组：左边拖入扫描页与目标表，右边按文件分组列出还原出的表")
    picture(doc, SHOTS / "3_预演.png", 15.4,
            "图 2　批量写入前的「预演」：先算出每张表会写多少格、为什么是 0，再决定要不要下载")
    picture(doc, SHOTS / "6_填进模板.png", 15.4,
            "图 3　按模板结构铺开的汇总视图：绿格已填、红格未找到，点格子可看来源页码")

    h2(doc, "2.5　结果")

    table(
        doc,
        ["指标", "结果", "怎么来的"],
        [
            ["代码规模", "≈7,100 行（后端 15 个模块 + 前端单页应用 + 测试工具）", "python / js 文件行数统计"],
            ["表格还原", "18 市 × 21 年 = 378 个观测，逐格核对全部命中", "人工金标抽检 + 端到端核对"],
            ["导入完整度", "有效数据格 179 → 195（+9%）", "同一批 12 张表，修复地名纠正前后对比"],
            ["性能", "删除文件 / 切换目标表：170 秒 → 0.2 秒；重启后首次分析 0.3 秒", "抽取结果两级缓存（内存 + 磁盘，带版本号失效）"],
            ["质量保障", "40 项单元测试 + 22 项 HTTP 接口回归测试，全绿", "自建测试套件，随版本交付"],
            ["部署形态", "本地离线，双击启动，零 API 成本，数据不出本机", "pythonw 无窗口进程 + Windows 计划任务守护"],
        ],
        widths=[2.6, 8.4, 5.8],
    )

    para(doc, "", space_after=8)
    h2(doc, "2.6　几个我踩过的坑")
    bullet(doc, "同样的数认成两个数：",
           "金额里千分位分隔符是可选的，正则写成可选就少了三位——5137.66 变成 513。"
           "补上分组约束并加回归测试，才算真的修好。")
    bullet(doc, "删个文件要等两分钟：",
           "最初删除文件会触发全量重新识别。定位后发现是「删完重跑」的偷懒写法，"
           "改成按来源名从记录库摘除 + 结果缓存，才降到 0.2 秒。"
           "这件事让我记住：慢不是问题，不知道慢在哪才是。")
    bullet(doc, "弹窗挡住整页：",
           "CSS 里 display:flex 盖掉了浏览器对 [hidden] 的默认隐藏，弹窗一直显示、像个死机页面——"
           "这类问题只有真当用户用起来才会暴露。")

    # ---------------- 项目二 ----------------
    chapter(doc, "03", "A 股行情数据分析与可视化", pb=False,
            subtitle="2026.08 — 2026.09　｜　独立开发　｜　AKShare · PyTorch · Flask · ECharts")

    h2(doc, "3.1　做了什么", space_before=6)
    para(doc, "独立完成「采集 → 清洗 → 统计 → 建模 → 可视化」全链路：用 AKShare 抓取 5 只 A 股共 485 个交易日的日线数据，"
              "构建可复现的数据管道，用 3σ 法则修复异常值、按 Z-Score 标准化，输出数据质量报告。",
         10.5, indent_first=True, space_after=6)

    h2(doc, "3.2　建模")
    bullet(doc, "ARIMA：", "ADF 检验判平稳 + AIC 网格搜索自动定阶，单只股票预测误差控制在 1.2% 以内（RMSE 0.12 元 / 股价约 12 元）。")
    bullet(doc, "LSTM：", "PyTorch 实现，滑动窗口 20、2 层 64 隐单元，与 ARIMA 做误差对照。")
    bullet(doc, "异常检测：", "孤立森林做多维量价异常检测，输出异常 Top10 供人工复核。")

    h2(doc, "3.3　可视化与接口")
    para(doc, "用 Flask 搭建 9 个 RESTful JSON 接口，ECharts 实现 5 个 KPI 卡片和 5 个联动图表"
              "（K 线 + 成交量、相关性热力图、异常 Top10、趋势均线、模型误差对比），"
              "100% 高度自适应布局，支持选股整屏联动刷新。",
         10.5, indent_first=True, space_after=6)

    h2(doc, "3.4　收获")
    para(doc, "这个项目让我第一次完整走通「数据管道 → 模型 → 接口 → 前端」的闭环。"
              "最大的体会是：模型精度不是终点，把结果讲清楚才是——所以图表比模型迭代花的时间更多。",
         10.5, indent_first=True, space_after=8)

    # ---------------- 项目三 ----------------
    chapter(doc, "04", "AI 全栈开发实践：Claude Code × DeepSeek", pb=True,
            subtitle="2026.05 — 2026.06　｜　独立开发　｜　Claude Code · DeepSeek API · GitHub Pages")

    h2(doc, "4.1　做了什么", space_before=6)
    bullet(doc, "模型接入：", "在 Claude Code 编程框架中完整接入 DeepSeek 大模型，打通「模型 API — 编程 Agent — 工程实践」全链路，可独立完成底座模型切换与参数调优。")
    bullet(doc, "全流程交付：", "借助 AI 完成需求分析、视觉与交互设计、编码实现、版本管理与线上部署，产出可公开访问的正式产品。")
    bullet(doc, "成果：", "个人简历网站已部署上线（GitHub Pages），含主题化视觉系统、响应式布局、滚动动效，持续迭代更新。")
    para(doc, "线上访问：https://cl364.github.io/zhang-lihan-resume/", 10, True, ACCENT, space_after=8)

    h2(doc, "4.2　我的判断")
    para(doc, "用 AI 写代码不难，难的是判断「哪里可以让 AI 做、哪里必须自己定」。"
              "我的原则是：结构和取舍自己定，重复劳动交给 AI；生成的东西必须自己读一遍、跑一遍、测得出来。",
         10.5, indent_first=True, space_after=8)

    # ---------------- 实习与技能 ----------------
    chapter(doc, "05", "实习经历 · 技能与工具", "Experience & Skills", pb=True)

    h2(doc, "5.1　升达—腾讯云数智产业学院专业实习　2024.11 — 2025.01", space_before=6)
    bullet(doc, "", "深耕网络安全与个人信息防护实操实训，拆解 15+ 真实网络安全事故案例，梳理攻击成因、传播链路与标准化应急处置流程，搭建完整数据安全防护体系。")
    bullet(doc, "", "实地研学大数据、AIGC 商业化落地场景，划分 6 类主流技术落地边界，配套输出场景化风险管控细则，形成产业风险对照清单。")

    h2(doc, "5.2　技能", space_before=16)
    table(
        doc,
        ["类别", "内容"],
        [
            ["编程语言", "Python（主力）、Java、SQL；了解 NoSQL"],
            ["数据分析", "Pandas / NumPy、Eviews、SPSS、数据可视化"],
            ["AI / 文档智能", "OCR（PP-OCR / onnxruntime）、版面分析与表格还原、信息抽取、大模型 API 接入"],
            ["后端 / 前端", "Flask、RESTful 接口设计、HTML/CSS/JavaScript、ECharts"],
            ["工程能力", "版本管理（Git）、单元测试 / 接口测试、本地离线部署、性能剖析与缓存优化"],
            ["语言 / 其他", "英语 CET-4、普通话二级甲等；Office 全系列熟练"],
        ],
        widths=[3.2, 13.6],
    )

    para(doc, "", space_after=10)
    h2(doc, "写在最后")
    para(doc, "这三个项目有一个共同点：起点都是一件「具体到有点枯燥」的事——"
              "抄年鉴数字、预测股价、把简历放到网上。我享受的是把它从「能不能做」推到「能不能用得顺手」的过程。",
         10.5, indent_first=True, space_after=6)
    para(doc, "如果只能留一句话，我希望是：我做过的东西都能跑，而且我能说清楚它为什么这么设计。",
         10.5, True, ACCENT, indent_first=True, space_after=10)

    add_page_number_footer(sec)
    sec.different_first_page_header_footer = True   # 封面不显示页码
    doc.save(OUT)
    print("saved", OUT)


if __name__ == "__main__":
    main()
