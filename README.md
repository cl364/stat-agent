# 统计年鉴智能填报系统 · Document AI

把统计年鉴的**扫描页 / PDF / Excel** 自动还原成「地区 × 年份」的表格，再按城市名对行、年份对列**写回你自己的 Excel 模板**——替代逐格手抄。

**本地离线运行，不联网、不调任何云端 API，零成本。**

<p>
  <img alt="python" src="https://img.shields.io/badge/Python-3.x-3776AB?logo=python&logoColor=white">
  <img alt="ocr" src="https://img.shields.io/badge/OCR-PP--OCR%20%2F%20onnxruntime-0F766E">
  <img alt="offline" src="https://img.shields.io/badge/offline-100%25-0F766E">
  <img alt="tests" src="https://img.shields.io/badge/tests-40%20unit%20%2B%2022%20api-brightgreen">
  <img alt="loc" src="https://img.shields.io/badge/LOC-~7.1k-lightgrey">
</p>

![主界面](docs/img/main.png)

> 在线项目页：**https://cl364.github.io/stat-agent/**（如果仓库改名，把地址同步改掉）

## 它解决什么

年鉴数据是「地区 × 年份」的二维表：18 个地级市、21 个年份、上百个指标。数字躺在扫描版 PDF 里，要进到一个已经排好版式的 Excel，只能一格一格手抄——一个指标 378 个数字，抄完还要核对，一上午就没了。

这个系统把这条链路自动化，并且**每个数字都能查到它来自哪个文件、第几页**。

## 怎么跑

```bash
pip install -r requirements.txt
python -m server            # 浏览器会自动打开 http://127.0.0.1:8777/
```

Windows 也可以直接双击 `启动网站.bat`（内部带失败自动重启）。

## 处理链路

| 环节 | 做什么 | 关键设计 |
|---|---|---|
| ① 判质量 | 判断 PDF 文字层能不能信 | 0–1 质量分（汉字占比 / 常用字覆盖 / 中英混杂），**< 0.45 转 OCR** |
| ② 认字 | 扫描页渲染 + OCR | PP-OCR（onnxruntime 本地推理） |
| ③ 还原表 | 把文字块拼回二维表 | **数字锚点定列** + 表头堆叠 + 单位传播，应对合并单元格 / 无线框 / 双语表头 |
| ④ 对实体 | 行名对齐标准地名 | **顺序约束 + 相似度**，自动纠正并剔除噪声行 |
| ⑤ 写回 | 城市对行、年份对列 | 多源冲突 latest / first / skip 消解，逐格记录来源页码 |

## 三个有代表性的设计

**质量门控** —— 有些 PDF 带文字层，但那是厂商用劣质 OCR 生成的，满是乱码，直接读比不读更糟。给每页打 0–1 质量分，低于 0.45 才走 OCR。实测一本 712 页的年鉴，质量只有 0.14 的页面被正确挑出来重新识别。

**数字锚定的表格还原** —— 通用表格模型依赖框线，年鉴偏偏经常没框线。换了个思路：数字的排列本身就是最可靠的信号——把数字单元格的中心点聚类成列，列左边那片文字自然就是行标签。

**地名自纠正** —— OCR 最容易把地名抠错：鹤璧、正顶山、开市、三门映市。这些行名对不上模板，导入时就静默少几行。用「顺序约束 + 相似度」对齐：年鉴的城市顺序是固定的，错字靠相似度补，实在认不出就整行丢弃，不让脏数据混进结果。

![预演](docs/img/preflight.png)

> 写入前可以「预演」：先算出每张表会落多少格、为什么是 0，再决定要不要下载。

## 为什么不用大模型

数字必须**可复现、可逐格溯源**，幻觉在这里是硬伤——错一位整张表就废。所以「数字抽取」全部交给确定性管线（OCR + 规则 + 模糊匹配），只在「名字像不像」这种语义模糊的地方用相似度算法。

## 结果

| 指标 | 数值 |
|---|---|
| 代码规模 | ≈7,100 行（后端 15 模块 + 前端单页应用 + 测试工具） |
| 表格还原 | 18 市 × 21 年 = 378 个观测，逐格核对全部命中 |
| 导入完整度 | 有效数据格 179 → 195（+9%），18 市全中 |
| 性能 | 删除文件 / 切换目标表：170 秒 → 0.2 秒；重启后首次分析 0.3 秒 |
| 质量保障 | 40 项单元测试 + 22 项 HTTP 接口回归测试，全绿 |
| 部署形态 | 本地离线、零 API 成本，数据不出本机 |

## 目录

```
agent/         抽取与对齐核心（15 个模块）
  ├─ sources.py     pdf / excel / image 入口
  ├─ scanned.py     文字层质量分 + 逐页 OCR 缓存
  ├─ ocr.py         RapidOCR / Windows / tesseract 三后端
  ├─ layout.py      文字块 → 矩阵（含数字锚点定列）
  ├─ tables.py      表格还原 + 城市名纠正
  ├─ records.py     记录库 + 多源冲突消解
  └─ workspace.py   会话状态、模板对齐、写回、导出
web/           原生 JS 单页界面（无框架、无构建）
server.py      标准库 HTTP 服务
tools/         造样例、自测、接口回归
docs/          项目展示页（GitHub Pages）
```

## 测试

```bash
python -m agent selftest      # 40 项断言
python tools/api_smoke.py     # 22 项接口回归
```

---

作者：张莉晗　·　作品集：[docs/index.html](docs/index.html)
