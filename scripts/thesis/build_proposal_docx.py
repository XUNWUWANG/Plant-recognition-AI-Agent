"""生成《本科毕业设计（论文）开题报告》Word 文档。"""

import os

from docx import Document
from docx.enum.section import WD_SECTION
from docx.enum.table import WD_TABLE_ALIGNMENT, WD_ALIGN_VERTICAL
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
OUT = os.path.join(ROOT, "docs", "thesis", "开题报告（给老师）.docx")

BODY_FONT = "宋体"
HEAD_FONT = "黑体"
LATIN_FONT = "Times New Roman"


def set_east_asia(obj, name):
    rpr = obj._element.get_or_add_rPr()
    rfonts = rpr.find(qn("w:rFonts"))
    if rfonts is None:
        rfonts = OxmlElement("w:rFonts")
        rpr.append(rfonts)
    rfonts.set(qn("w:eastAsia"), name)


def style_run(run, name=BODY_FONT, size=12, bold=False):
    run.font.name = LATIN_FONT
    set_east_asia(run, name)
    run.font.size = Pt(size)
    run.bold = bold
    run.font.color.rgb = RGBColor(0, 0, 0)


def setup_styles(doc):
    normal = doc.styles["Normal"]
    normal.font.name = LATIN_FONT
    normal.font.size = Pt(12)
    set_east_asia(normal, BODY_FONT)
    pf = normal.paragraph_format
    pf.line_spacing = 1.5
    pf.first_line_indent = Pt(24)

    for name, size in (("Heading 1", 16), ("Heading 2", 14)):
        st = doc.styles[name]
        st.font.name = LATIN_FONT
        st.font.size = Pt(size)
        st.font.bold = True
        st.font.color.rgb = RGBColor(0, 0, 0)
        set_east_asia(st, HEAD_FONT)
        st.paragraph_format.first_line_indent = Pt(0)
        st.paragraph_format.space_before = Pt(12)
        st.paragraph_format.space_after = Pt(6)
        st.paragraph_format.keep_with_next = True


def body(doc, text, indent=True, size=12, bold=False, align=None):
    p = doc.add_paragraph()
    p.paragraph_format.first_line_indent = Pt(24) if indent else Pt(0)
    if align is not None:
        p.alignment = align
    style_run(p.add_run(text), size=size, bold=bold)
    return p


def bullet(doc, text):
    p = doc.add_paragraph(style="List Bullet")
    p.paragraph_format.first_line_indent = Pt(0)
    p.paragraph_format.space_after = Pt(0)
    style_run(p.add_run(text))
    return p


def heading(doc, text, level=1):
    p = doc.add_heading(level=level)
    p.paragraph_format.first_line_indent = Pt(0)
    style_run(p.add_run(text), name=HEAD_FONT, size=16 if level == 1 else 14, bold=True)
    return p


def shade(cell, fill):
    tcpr = cell._tc.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:fill"), fill)
    tcpr.append(shd)


def table(doc, headers, rows, widths, keep_together=True):
    t = doc.add_table(rows=1, cols=len(headers))
    t.style = "Table Grid"
    t.alignment = WD_TABLE_ALIGNMENT.CENTER
    t.autofit = False
    for i, w in enumerate(widths):
        for cell in t.columns[i].cells:
            cell.width = Cm(w)
    hdr = t.rows[0].cells
    for i, text in enumerate(headers):
        hdr[i].text = ""
        p = hdr[i].paragraphs[0]
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p.paragraph_format.first_line_indent = Pt(0)
        style_run(p.add_run(text), size=10.5, bold=True)
        shade(hdr[i], "E7E6E6")
        hdr[i].vertical_alignment = WD_ALIGN_VERTICAL.CENTER
    for row in rows:
        cells = t.add_row().cells
        for i, text in enumerate(row):
            cells[i].text = ""
            p = cells[i].paragraphs[0]
            p.paragraph_format.first_line_indent = Pt(0)
            p.paragraph_format.space_after = Pt(0)
            style_run(p.add_run(str(text)), size=10.5)
            cells[i].vertical_alignment = WD_ALIGN_VERTICAL.CENTER
    for idx, row in enumerate(t.rows):
        trpr = row._tr.get_or_add_trPr()
        trpr.append(OxmlElement("w:cantSplit"))
        if keep_together and idx < len(t.rows) - 1:
            for cell in row.cells:
                for p in cell.paragraphs:
                    p.paragraph_format.keep_with_next = True
    return t


def figure(doc, path, width_cm, caption):
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.first_line_indent = Pt(0)
    p.paragraph_format.space_before = Pt(6)
    p.paragraph_format.space_after = Pt(2)
    p.add_run().add_picture(path, width=Cm(width_cm))
    c = doc.add_paragraph()
    c.alignment = WD_ALIGN_PARAGRAPH.CENTER
    c.paragraph_format.first_line_indent = Pt(0)
    c.paragraph_format.space_after = Pt(6)
    style_run(c.add_run(caption), size=9.5)


def add_page_number(section):
    section.different_first_page_header_footer = True
    footer = section.footer
    p = footer.paragraphs[0]
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    style_run(p.add_run("第 "), size=9)
    run = p.add_run()
    fld1 = OxmlElement("w:fldChar")
    fld1.set(qn("w:fldCharType"), "begin")
    instr = OxmlElement("w:instrText")
    instr.set(qn("xml:space"), "preserve")
    instr.text = "PAGE"
    fld2 = OxmlElement("w:fldChar")
    fld2.set(qn("w:fldCharType"), "end")
    run._r.append(fld1)
    run._r.append(instr)
    run._r.append(fld2)
    style_run(run, size=9)
    style_run(p.add_run(" 页"), size=9)

    header = section.header
    hp = header.paragraphs[0]
    hp.alignment = WD_ALIGN_PARAGRAPH.CENTER
    style_run(hp.add_run("本科毕业设计（论文）开题报告"), size=9)


def cover(doc):
    for _ in range(3):
        doc.add_paragraph()
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    style_run(p.add_run("本科毕业设计（论文）"), name=HEAD_FONT, size=26, bold=True)
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    style_run(p.add_run("开 题 报 告"), name=HEAD_FONT, size=26, bold=True)

    for _ in range(3):
        doc.add_paragraph()

    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.first_line_indent = Pt(0)
    style_run(p.add_run("题　目：面向植物养护问答的轻量 Agentic RAG 方法研究与实现"), size=14)

    for _ in range(2):
        doc.add_paragraph()

    info = [
        ("学生姓名", "________________"),
        ("学　　号", "________________"),
        ("专　　业", "________________"),
        ("指导教师", "________________"),
    ]
    for label, value in info:
        p = doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p.paragraph_format.first_line_indent = Pt(0)
        p.paragraph_format.space_after = Pt(10)
        style_run(p.add_run(label + "：" + value), size=14)

    for _ in range(4):
        doc.add_paragraph()
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    style_run(p.add_run("2026 年 11 月"), size=14)


def main():
    doc = Document()
    setup_styles(doc)
    sec = doc.sections[0]
    sec.page_width = Cm(21.0)
    sec.page_height = Cm(29.7)
    sec.top_margin = Cm(2.54)
    sec.bottom_margin = Cm(2.54)
    sec.left_margin = Cm(3.17)
    sec.right_margin = Cm(3.17)
    add_page_number(sec)

    cover(doc)
    doc.add_page_break()

    heading(doc, "一、选题背景与意义")
    body(doc, "前期已完成一个可运行的植物识别与养护问答系统：用户上传植物照片，系统识别植物名称，"
              "从本地知识库检索养护资料，再由大语言模型组织成养护建议。系统整体可运行，但中间的检索环节存在三个明确问题：")
    bullet(doc, "检索采用字面子串匹配，用户换一种说法就可能查不到；")
    bullet(doc, "检索只能使用识别出的植物名，不能接受自由提问；")
    bullet(doc, "没有“结果不够好就换一种查法”的自检机制。")
    body(doc, "本课题不改动图像识别与大模型生成两端，聚焦检索与检索决策：让系统支持自由提问，"
              "按问题特点选择检索方式，并在检索质量不足时纠正。其意义在于：在小型中文垂直知识库上，"
              "把“检索决策到底有没有用、值不值得多花一次大模型调用”用可复现的实验讲清楚，"
              "为轻量 Agentic RAG 提供实证依据，而不是只做功能堆叠。")

    heading(doc, "二、国内外研究现状")
    body(doc, "国内已有较扎实的垂直领域实践。吴桓宇等在《农业工程学报》提出面向水稻病虫害的 AgenticGraphRAG，"
              "用 ReAct 驱动向量检索与知识图谱检索，说明“农业 + Agentic RAG”已有先例；"
              "孙先鹏等在《农业机械学报》构建设施园艺知识库问答 PengKGPT，验证了园艺领域“本地知识库 + 混合检索 + 大模型”的可行性；"
              "李俊奇等的铁科智问、李华等的 DeepSeek+RAG 事故报告问答，则提供了中文垂直领域系统落地的工程参考。")
    body(doc, "国外方面，Adaptive-RAG 按问题复杂度选择检索策略，Self-RAG 让模型自行判断是否检索与结果是否相关，"
              "CRAG 在检索后评估质量并触发换路，RRF 与 BM25 则分别是融合与关键词检索的经典方法。"
              "这些工作构成了本课题“按查询选路 + 检索后纠错 + 轻量 Agentic 决策”的方法基础。")
    body(doc, "总体来看，已有工作多依赖知识图谱、模型微调或大规模语料；"
              "在小型中文植物养护知识库上，规则路由是否足够、轻量 Agentic 是否值得，仍缺少公平、可复现的对照实验。"
              "本课题补的正是这一块：不建知识图谱、不训练模型、不宣称算法原创，重点做检索决策设计与评测，"
              "并把负结果也作为可复现的结论。")

    heading(doc, "三、研究内容与拟解决的关键问题")
    heading(doc, "（一）下一阶段研究内容", 2)
    body(doc, "在现有规则路由之上，增加一层轻量 Agentic 检索决策：")
    bullet(doc, "大模型判断第一次检索的证据是否充分；")
    bullet(doc, "不充分时，在 BM25、稠密向量、混合检索之间重选一次；")
    bullet(doc, "最多重试一次，不改写用户问题，不做多轮对话；")
    bullet(doc, "只在“无植物名、首轮覆盖度低、首轮相似度低”时触发，控制调用成本；")
    bullet(doc, "评测采用“录制 + 回放”，打分阶段不调用大模型，保证可复现；")
    bullet(doc, "达不到预注册验收线就默认关闭，并如实写负结果。")

    heading(doc, "（二）拟解决的关键问题", 2)
    body(doc, "1. 规则路由在质量上并不占优，Agentic 决策能否在盲题或弱信号查询上带来可测的提升？")
    body(doc, "2. 多一次大模型调用的质量收益，是否足以抵消延迟与成本？")
    body(doc, "3. 如何保证评测公平、可复现，避免“看完结果再改规则”？")

    heading(doc, "（三）工作边界", 2)
    body(doc, "不训练图像识别模型，不微调大语言模型，不构建大规模知识图谱，不做多轮对话与查询改写；"
              "图像识别与界面沿用前期成果，不计入本次工作量。")

    heading(doc, "四、研究方法与技术路线")
    body(doc, "技术路线为：数据准备 → 多路检索 → 检索决策 → 建议生成 → 离线评测。具体方法如下：")
    bullet(doc, "检索层：BM25 负责植物名、别名、学名等精确词；稠密向量负责口语化症状描述；RRF 融合两路结果。")
    bullet(doc, "规则基线：按查询特征选路（本名/别名/症状词），用首条覆盖率与余弦判断是否回退，"
                "有植物名时只在对应植物的小节内排序，库外问题走低置信度提示。")
    bullet(doc, "Agentic 层：门控触发后，大模型输出严格 JSON，判断“是否充分”与“换哪个工具”，"
                "最多重查一次；超时、无 Key、解析失败时回退到规则路由。")
    bullet(doc, "评测层：主评测 120 题与盲测 90 条分开报告；P1（统一实体过滤）与 P2（原五组）双协议；"
                "Top-1、Recall@5、MRR 同时报告，附 Wilson/bootstrap 区间与 McNemar/配对检验；"
                "另做阈值敏感性、分路线延迟、库外误接收/误拒率与错误分类。")
    bullet(doc, "数据与工程：知识库按“植物 + 小节”分块，缓存按内容哈希失效；逐题结果写入 SQLite，保证可追溯。")

    heading(doc, "五、已完成工作与研究基础")
    body(doc, "目前检索子系统与评测体系已经落地，可直接作为本课题的实验基础：")
    table(doc,
          ["项目", "完成情况"],
          [
              ["知识库", "20 种植物 × 7 个小节，共 140 个知识片段"],
              ["检索实现", "BM25、Qwen3-Embedding 语义检索、RRF 融合"],
              ["决策实现", "规则路由、质量回退、实体过滤、库外闸门"],
              ["主评测集", "120 题（点名/症状/别名/多意图/库外）"],
              ["盲测集", "90 题（60 道无植物名可答题 + 30 道库外题）"],
              ["对照实验", "原始 5 组 + P1/P2 公平协议 + 实体过滤消融"],
              ["工程验证", "16 项单元测试全绿；界面可运行；评测可离线复现"],
          ],
          [3.2, 11.0])
    figure(doc, os.path.join(ROOT, "docs", "thesis", "figures", "ui_screenshot.png"), 13.2,
           "图 1  系统界面：支持照片识别、自由问答与养护建议（本地路线零 API）")

    body(doc, "关键结果（120 题，P1 统一实体过滤）：", indent=False, bold=True)
    table(doc,
          ["配置", "Top-1", "Recall@5", "MRR", "均值延迟"],
          [
              ["dense+filter", "0.700", "0.950", "0.836", "810 ms"],
              ["hybrid+filter", "0.682", "0.932", "0.824", "842 ms"],
              ["adaptive（规则路由）", "0.655", "0.927", "0.804", "605 ms"],
          ],
          [4.4, 2.2, 2.6, 2.2, 2.8])
    figure(doc, os.path.join(ROOT, "docs", "thesis", "figures", "p1_comparison.png"), 15.0,
           "图 2  P1 公平对照结果（120 题；数据来自 results/retrieval/检索对比表.md）")
    body(doc, "由此得到三点与课题直接相关的结论：")
    bullet(doc, "实体过滤是主要增益：有植物名时，把检索限制在该植物的小节内，效果提升最大；")
    bullet(doc, "规则路由没有质量优势：adaptive 与 dense+filter 的质量差置信区间跨 0，"
                "但在 90 条盲测上与最佳无过滤基线等价（0.533 vs 0.558，差 −0.025）；")
    bullet(doc, "规则路由有延迟优势：均值延迟约低 25%（605 ms vs 810/842 ms），"
                "说明它的价值是省时间，而不是提质量——这正是下一阶段验证轻量 Agentic 的动机。")
    body(doc, "上述结果均有对应的评测表、错误案例、阈值敏感性、延迟、库外问题与 SQLite 日志，"
              "可现场打开核查，不是口头描述。")

    heading(doc, "六、进度安排")
    table(doc,
          ["时间", "工作内容"],
          [
              ["2026.11–12", "方案定稿，与指导教师确认题目与范围；不展开开发"],
              ["2027.01", "实现轻量 Agentic 决策层，接入问答路线，完成录制/回放"],
              ["2027.02", "主评测 + 盲测 + 消融，误差分析，确定最终结论"],
              ["2027.03", "论文初稿"],
              ["2027.04–05", "系统完善、论文修改、答辩准备"],
              ["2027.06", "答辩"],
          ],
          [3.4, 11.0])

    heading(doc, "七、预期成果")
    bullet(doc, "可运行的植物养护问答系统（支持纯文字、纯图片、图片+追问；本地路线零 API）；")
    bullet(doc, "检索决策子系统：规则基线 + 轻量 Agentic 决策，附完整的接口与数据设计；")
    bullet(doc, "可复现的评测报告：主评测、盲测、消融、延迟、阈值敏感性、错误分析；")
    bullet(doc, "毕业设计论文与相关代码、评测产物。")

    heading(doc, "八、风险与应对")
    table(doc,
          ["风险", "应对措施"],
          [
              ["Agentic 做了但不涨点", "预注册负结果口径；默认关闭；论文保留“自适应检索 + 公平评测”的完整贡献"],
              ["API 成本与延迟上升", "只对弱信号查询调用；最多重试一次；录制回放评测；本地路线零 API"],
              ["知识库规模小，结论外推有限", "明确限定在 20 种植物、140 个片段；报告置信区间，不夸大到开放域"],
              ["与前期项目区分不清", "前期为识图与界面；本次新增为检索、决策与评测，文档中已划清"],
              ["初试前时间紧", "现在只做设计定稿；开发集中在初试后"],
          ],
          [4.2, 11.0])

    heading(doc, "九、主要参考文献")
    refs = [
        "[1] 吴桓宇, 陈明, 郭钦鸿. 基于大语言模型与知识图谱的水稻病虫害专家系统[J]. 农业工程学报, 2025, 41(22): 244-255. DOI: 10.11975/j.issn.1002-6819.202504254.",
        "[2] 孙先鹏, 项颖峰, 付颖, 张晨阳, 吴伟骏. 设施园艺辅助生产的知识增强大语言模型 PengKGPT 研究[J]. 农业机械学报, 2026(3): 270-283. DOI: 10.6041/j.issn.1000-1298.2026.03.026.",
        "[3] 李俊奇, 李子林, 王跃, 李雪山. 基于检索增强与知识库融合的铁科智问系统设计与实现[J]. 铁路计算机应用, 2026, 35(5): 42-45. DOI: 10.3969/j.issn.1005-8451.2026.05.07.",
        "[4] 李华, 吴立舟, 李新宏, 张越, 冯垚, 覃紫芸. 基于 DeepSeek 与 RAG 的事故调查报告知识生成模型[J]. 中国安全科学学报, 2026, 36(1): 26-34. DOI: 10.16265/j.cnki.issn1003-3033.2026.01.0840.",
        "[5] JEONG S, BAEK J, CHO S, et al. Adaptive-RAG: learning to adapt retrieval-augmented large language models through question complexity[C]//NAACL 2024. 2024: 7036-7050. DOI: 10.18653/v1/2024.naacl-long.389.",
        "[6] ASAI A, WU Z, WANG Y, et al. Self-RAG: learning to retrieve, generate, and critique through self-reflection[C]//ICLR 2024. 2024. arXiv:2310.11511.",
        "[7] YAN S Q, GU J C, ZHU Y, et al. Corrective retrieval augmented generation[EB/OL]. arXiv:2401.15884, 2024.",
        "[8] CORMACK G V, CLARKE C L A, BÜTTCHER S. Reciprocal rank fusion outperforms Condorcet and individual rank learning methods[C]//SIGIR 2009. 2009: 758-759. DOI: 10.1145/1571941.1572114.",
        "[9] ROBERTSON S, ZARAGOZA H. The probabilistic relevance framework: BM25 and beyond[J]. Foundations and Trends in Information Retrieval, 2009, 3(4): 333-389.",
    ]
    for ref in refs:
        p = doc.add_paragraph()
        p.paragraph_format.first_line_indent = Pt(0)
        p.paragraph_format.left_indent = Pt(0)
        p.paragraph_format.space_after = Pt(3)
        style_run(p.add_run(ref), size=10.5)

    heading(doc, "十、指导教师意见")
    for _ in range(5):
        p = doc.add_paragraph()
        p.paragraph_format.first_line_indent = Pt(0)
        style_run(p.add_run("　"))
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    p.paragraph_format.first_line_indent = Pt(0)
    style_run(p.add_run("指导教师签名：________________　　　年　　月　　日"), size=12)

    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    doc.save(OUT)
    print("saved", OUT)


if __name__ == "__main__":
    main()
