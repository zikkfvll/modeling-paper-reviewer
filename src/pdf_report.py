"""Optional, local PDF export. No HTML, links, images or markup from the manuscript."""

import re
from collections import Counter
from importlib.util import find_spec
from pathlib import Path
from xml.sax.saxutils import escape

FONTS = [
    ("/System/Library/Fonts/STHeiti Light.ttc", "/System/Library/Fonts/STHeiti Medium.ttc", 1),
    ("/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc", "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc", 0),
    ("C:/Windows/Fonts/msyh.ttc", "C:/Windows/Fonts/msyhbd.ttc", 0),
]


def fonts():
    return next((pair for pair in FONTS if all(Path(f).is_file() for f in pair[:2])), None)


def available():
    return bool(find_spec("reportlab") and fonts())


def render(d, target):
    """Typeset an existing review; never re-run inference just to export a file."""
    if not available():
        return False
    from reportlab.lib.colors import HexColor as color
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.platypus import (
        CondPageBreak,
        HRFlowable,
        KeepTogether,
        Paragraph,
        SimpleDocTemplate,
        Spacer,
    )

    normal, bold, index = fonts()
    if "ReviewSC" not in pdfmetrics.getRegisteredFontNames():
        pdfmetrics.registerFont(TTFont("ReviewSC", normal, subfontIndex=index))
        pdfmetrics.registerFont(TTFont("ReviewBold", bold, subfontIndex=index))
    W, H = A4
    ink, teal, muted, line = "#172e44", "#08665d", "#526776", "#d8e2e5"
    accents = {
        "确定矛盾": "#a33827",
        "待核实": "#895519",
        "条件结论": "#2d5890",
        "复算相容": teal,
        "证据不足": muted,
    }
    missing = set()
    seen = pdfmetrics.getFont("ReviewSC").face.charToGlyph

    def clean(s):
        s = re.sub(r"[\x00-\x1f]", " ", str(s)).replace("∗", "*")
        out = []
        for ch in s:
            if ord(ch) not in seen:
                missing.add(ord(ch))
                ch = f"[U+{ord(ch):04X}]"
            out.append(ch)
        return "".join(out)

    def para(text, size=10.5, fill=ink, strong=False, before=0, after=5, **props):
        style = ParagraphStyle(
            "review",
            fontName="ReviewBold" if strong else "ReviewSC",
            fontSize=size,
            leading=size * 1.63,
            textColor=color(fill),
            spaceBefore=before,
            spaceAfter=after,
            wordWrap="CJK",
            splitLongWords=1,
            allowWidows=0,
            allowOrphans=0,
            **props,
        )
        return Paragraph(escape(clean(text)), style)

    def quote(text):
        return para(
            text,
            9,
            muted,
            leftIndent=9,
            rightIndent=9,
            before=5,
            after=10,
            backColor=color("#f1f5f7"),
            borderPadding=5,
        )

    def refs(items):
        return [
            quote(
                ("题面" if r["doc"] == "problem" else "论文")
                + f"第 {r['page']} 页"
                + ("（OCR）" if r["ocr"] else "")
                + "　"
                + r["text"]
            )
            for r in items
        ]

    def page_label(nums):
        return "论文第 " + "、".join(str(p) for p in nums) + " 页" if nums else "未唯一定位"

    class Book(SimpleDocTemplate):
        def afterFlowable(self, flow):
            if hasattr(flow, "mark"):
                name, text = flow.mark
                self.canv.bookmarkPage(name)
                self.canv.addOutlineEntry(text, name, 0, closed=False)

    def furnishings(canvas, doc):
        canvas.saveState()
        canvas.setFillColor(color(teal))
        canvas.setFont("ReviewBold", 10)
        canvas.drawString(43, H - 37, "数模审稿室")
        canvas.setFont("ReviewSC", 9)
        canvas.setFillColor(color(muted))
        name = clean(d["source"]["filename"])
        if len(name) > 42:
            name = name[:39] + "…"
        canvas.drawRightString(W - 43, H - 37, name)
        canvas.setStrokeColor(color(line))
        canvas.line(43, H - 47, W - 43, H - 47)
        canvas.line(43, 46, W - 43, 46)
        canvas.drawString(43, 29, "原稿位置均为 PDF 物理页码　·　模拟评议仅供改稿参考")
        canvas.drawRightString(W - 43, 29, f"报告  /  {doc.page:02d}")
        canvas.restoreState()

    dmodel, source, problem = d["deep"], d["source"], d["problem"]
    doc = Book(
        str(target),
        pagesize=A4,
        leftMargin=38,
        rightMargin=38,
        topMargin=56,
        bottomMargin=54,
        title="数学建模论文审稿意见",
        author="数模审稿室",
    )
    story = []

    def heading(title, first=False):
        if not first:
            story.append(CondPageBreak(155))
        h = para(
            title, 21 if first else 16, ink, True, before=0 if first else 11, after=7, keepWithNext=True
        )
        h.mark = ("section" + str(len(story)), title)
        story.append(h)

    def article(title, label, parts, accent=teal):
        elements = [
            Spacer(1, 5),
            HRFlowable(width="100%", thickness=0.6, color=color(line)),
            para(label, 9, accent, True, before=7, after=2, keepWithNext=True),
            para(title, 12.4, ink, True, after=4, keepWithNext=True),
        ]
        story.append(KeepTogether(elements + parts))

    heading("数学建模论文审稿意见", True)
    story.append(para(source["filename"], 12, teal, True))
    story.append(
        para(
            f"{source['physical_pages']} 页论文　·　"
            + (f"题面 {problem['physical_pages']} 页" if problem else "未附赛题")
            + "　·　"
            + d["state_label"]
            + "　"
            + dmodel["engine"],
            10,
            muted,
        )
    )
    counts = Counter(r["status"] for r in d["findings"])
    story.append(
        para(
            " · ".join(f"{s} {counts[s]} 项" for s in accents),
            10,
            ink,
            True,
            before=11,
            after=15,
            leftIndent=8,
            rightIndent=8,
            backColor=color("#e6f3f0"),
            borderPadding=7,
        )
    )
    cov = dmodel["coverage"]
    story.append(
        para(
            d["profile"] + "。统计仅含规则项，多个问题可能同源。未匹配的内容仍可能有误。"
            "引文根据原稿文字层或本机 OCR 定位，图像读数和模型判断均需回查原页。",
            10,
            muted,
        )
    )
    if dmodel["mode"] == "deep":
        story.append(
            para(
                f"语义精读涉及 {len(cov['text_pages'])} 页文字，"
                f"看过 {len(cov['visual_pages'])} 个候选图表或扫描页，视觉模型每页至多选一处。"
                f"有 {cov.get('screened', 0)} 条候选意见在复核中被舍弃或重写。",
                10,
                muted,
            )
        )
    for warning in dmodel["warnings"]:
        story.append(para(warning, 10, "#913b27"))
    heading("优先修改")
    issues = [item for item in d["findings"] if item["status"] in ("确定矛盾", "条件结论", "待核实")]
    if not issues:
        story.append(para("规则未定位明确冲突。请结合下方原文和评议重新核对核心结论。"))
    for i, r in enumerate(issues[:3], 1):
        story.append(
            KeepTogether(
                [
                    para(f"{i}　{r['title']}　·　{page_label(r['pages'])}", 11, ink, True, before=5),
                    para(r["next_step"], 10.3, teal, leftIndent=16),
                ]
            )
        )
    if dmodel["tasks"]:
        heading("逐问对照")
        story.append(para("分组及匹配可能不完整。未能定位直接回应不能据此认定缺答。", 9.5, muted))
        for t in dmodel["tasks"]:
            body = refs(t["requirements"])
            if t.get("answer"):
                body += [para(t["answer"])] + refs(t["refs"]) + [para("建议　" + t["action"], 10.3, teal)]
            article(t["label"], f"题面第 {t['number']} 项　·　{t['status']}", body)
    if d["findings"]:
        heading("逐项复核")
        for f in d["findings"]:
            body = [para(f["proof"])]
            if f["source"]:
                body.append(quote(f["source"]))
            body.append(para("建议　" + f["next_step"], 10.3, teal))
            article(
                f["title"], f["status"] + "　·　" + page_label(f["pages"]), body, accents[f["status"]]
            )
    if dmodel["reviews"]:
        heading("主张与反例")
        for r in dmodel["reviews"]:
            article(
                r["title"],
                r["topic"] + "　·　待核实",
                [para(r["reason"])] + refs(r["refs"]) + [para("建议　" + r["action"], 10.3, teal)],
            )
    if dmodel["visuals"]:
        heading("原页图表复核")
        story.append(
            para(
                "表格文字层复核直接比较印刷值。其余记录来自模型读图，数值与单位仍应回查原页。", 9.5, muted
            )
        )
        for v in dmodel["visuals"]:
            parts = [para(v["observation"]), para("复核　" + v["verify"], 10.3, teal)]
            if v["unconfirmed"]:
                parts.append(
                    para("未在同页摘录匹配的读数　" + "、".join(v["unconfirmed"]), 9.3, "#895519")
                )
            origin = "表格文字层复核" if v.get("origin") == "table_text" else "图像线索"
            article(v["label"], f"{origin}　·　论文第 {v['page']} 页", parts, muted)
    if dmodel["panels"]:
        heading("模拟评委与答辩")
        for p in dmodel["panels"]:
            article(
                p["dimension"],
                "模拟评议",
                [para(p["comment"])]
                + refs(p["refs"])
                + [
                    para("答辩追问　" + p["question"], 10.5, teal, True),
                    para("改稿建议　" + p["action"]),
                ],
            )
    elif d["reading_prompts"]:
        heading("规则生成的阅读提示")
        for p in d["reading_prompts"]:
            article(
                p["dimension"],
                page_label(p["pages"]),
                [para(p["comment"]), para(p["question"], 10.5, teal)],
            )
    if d["repeated_values"]:
        heading("跨页数字回查")
        story.append(para("相同读数不代表同一情景或同一指标，以下最多列十项。", 9.5, muted))
        for t in d["repeated_values"][:10]:
            story.append(
                KeepTogether(
                    [
                        para(t["literal"] + "　·　" + page_label(t["pages"]), 10, teal, True, before=5),
                        para(t["first"] + "　/　" + t["last"], 9.5, muted),
                    ]
                )
            )
    heading("原稿页索引")
    for entry in d["page_index"]:
        title = " · ".join(entry["headings"][:2]) or "、".join(entry["topics"]) or "查看原页"
        nums = [
            label + " " + "、".join(entry[k])
            for label, k in [("图", "figures"), ("表", "tables"), ("式", "equations")]
            if entry[k]
        ]
        info = [f"{entry['page']:02}　{title}"] + nums + (["OCR"] if entry["ocr"] else [])
        story.append(para("　·　".join(info), 9.5, ink, after=3))
    heading("版本与覆盖范围")
    for key in ("page_budget", "ai", "ocr", "references", "citations_matched"):
        if key in d["facts"]:
            item = d["facts"][key]
            story.append(para(f"{item['basis']}　{item['value']} {item['unit']}", 9.5, muted))
    if cov.get("repeated_text_pages"):
        story.append(
            para(
                page_label(cov["repeated_text_pages"]) + "另有仅含重复字符的片段，已跳过这些片段。",
                9.5,
                muted,
            )
        )
    if cov.get("unexpanded"):
        story.append(para(f"另有 {cov['unexpanded']} 组候选摘录未展开反例检验。", 9.5, muted))
    if cov.get("visual_skipped"):
        story.append(
            para("未形成图表意见的原页　" + "、".join(map(str, cov["visual_skipped"])), 9.5, muted)
        )
    for name, info in [("论文", source), ("题面", problem)]:
        if info:
            story.append(para(f"{name} SHA-256　" + info["sha256"], 8.7, muted))
    if missing:
        story.append(para("字体不含的字符以 Unicode 编号标出。可对照 JSON 中的原始摘录。", 9.5, muted))
    doc.build(story, onFirstPage=furnishings, onLaterPages=furnishings)
    return True


def try_render(d, target):
    """Keep other exports usable when fonts or a PDF rendering dependency are unavailable."""
    try:
        return render(d, target)
    except Exception:
        Path(target).unlink(missing_ok=True)
        return False
