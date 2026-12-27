"""One source of truth for web, CLI, Markdown and JSON exports."""

import json
import re
import tempfile
from collections import Counter
from pathlib import Path

from deep import blank
from evidence import ASK, CONFLICT, LABELS, LIMIT, OK, SKIP, filehash
from judge import judge

STATE = {
    "done": "已完成模型深审",
    "partial": "模型深审部分完成",
    "rules": "仅规则核查",
    "failed": "模型深审未完成，保留规则核查",
}
FOCUS = {
    "capacity.deadline",
    "water.capacity",
    "ideal.duration",
    "ideal.cost",
    "validation.reuse",
    "claim.causal",
    "logic.optimality",
    "carbon.power",
    "prob.bound",
}
PRIORITY = ["复核主要结论", "复核条件与口径", "补充证据", "留作对照"]


def tier(f):
    if f.status == OK:
        return 3
    if f.status == SKIP:
        return 2
    if f.status == CONFLICT or f.rule in FOCUS:
        return 0
    return 1


def data(a, deep=None):
    def meta(d):
        return (
            {
                "filename": d.name,
                "physical_pages": len(d.pages),
                "sha256": d.sha,
                "ocr_pages": sorted(d.ocr),
            }
            if d
            else None
        )

    deep = deep if deep is not None else blank(a, "rules")
    checks = sorted(a.checks, key=lambda f: (tier(f), LABELS.index(f.status), f.pages))
    return {
        "format": 2,
        "source": meta(a.doc),
        "problem": meta(a.question),
        "profile": a.profile,
        "facts": a.facts,
        "page_index": a.index,
        "findings": [dict(f.record(), priority=PRIORITY[tier(f)]) for f in checks],
        "deep": deep,
        "state_label": STATE[deep["state"]],
        "reading_prompts": judge(a) if not deep["panels"] else [],
        "repeated_values": a.tracks,
    }


def safe(text):
    return re.sub(r"([\\\x60*_{}\[\]<>|!#])", r"\\\1", re.sub(r"[\x00-\x1f]+", " ", str(text)))


def pages(ps):
    return "第 " + "、".join(str(i) for i in ps) + " 页" if ps else "未唯一定位原页"


def totals(a):
    counts = Counter(x.status for x in a.checks)
    return " · ".join(f"{k} {counts[k]} 项" for k in LABELS)


def reference(refs):
    output = []
    for r in refs:
        label = "题面" if r["doc"] == "problem" else "论文"
        mark = "（OCR 识别）" if r["ocr"] else ""
        output += [f"> {label}第 {r['page']} 页{mark}　{safe(r['text'])}", ""]
    return output


def markdown(d):
    source, problem, model = d["source"], d["problem"], d["deep"]
    counts = Counter(f["status"] for f in d["findings"])
    f, cov = d["facts"], model["coverage"]
    out = [
        f"# 数学建模审稿意见｜{safe(source['filename'])}",
        "",
        f"**{d['state_label']}**　{safe(model['engine'])}",
        "",
        f"论文共 {source['physical_pages']} 个 PDF 物理页。采用{safe(d['profile'])}。"
        f"识别到 {f['figures']['value']} 个图号、{f['tables']['value']} 个表号和 "
        f"{f['equations']['value']} 个行末公式编号。",
        "",
        f"题面为 {safe(problem['filename'])}。" if problem else "未提供题面，未判定各问是否交付。",
        "",
        " · ".join(f"{k} {counts[k]}" for k in LABELS),
        "",
        "统计仅包含规则检查项。页码从 PDF 首页算起。未命中的内容仍可能有误。"
        "图像读数、模型解释和答辩追问都需回看原稿，不代表官方评审或获奖预测。",
        "",
    ]
    if model["mode"] == "deep":
        out += [
            f"模型精读覆盖 {len(cov['text_pages'])} 页文字。识别到 {len(cov['visual_candidates'])} "
            f"个候选图表或扫描页，实际读图 {len(cov['visual_pages'])} 页，视觉模型每页最多选一处。",
            "",
        ]
        if cov.get("repeated_text_pages"):
            out += [f"{pages(cov['repeated_text_pages'])}另有仅含重复字符的片段，已跳过这些片段。", ""]
        if cov.get("unexpanded"):
            out += [f"另有 {cov['unexpanded']} 组候选摘录未展开反例检验。", ""]
    for key in ("page_budget", "ai", "ocr", "references", "citations_matched"):
        if key in f:
            item = f[key]
            out += [f"- {safe(item['basis'])}　{item['value']} {item['unit']}"]
    out += [""]
    for warning in model["warnings"]:
        out += [f"**注意**　{safe(warning)}", ""]
    out += ["## 优先修改", ""]
    risky = [r for r in d["findings"] if r["status"] in (CONFLICT, LIMIT, ASK)]
    for i, item in enumerate(risky[:3], 1):
        out += [
            f"{i}. **{safe(item['title'])}**（{item['status']}，{pages(item['pages'])}）　{safe(item['next_step'])}"
        ]
    if not risky:
        out += ["规则未定位明确的冲突或复查项。请结合下方原文与评议核对主要结论。"]
    if model["reviews"]:
        out += [
            "",
            "## 主张与反例",
            "",
            "下列意见基于模型选取的原句，命中可验证的推理问题时附程序反例。引文可定位，推论仍可能有误。",
            "",
        ]
    for item in model["reviews"]:
        out += [
            f"### {safe(item['title'])}（待核实）",
            "",
            safe(item["reason"]),
            "",
            "建议　" + safe(item["action"]),
            "",
        ] + reference(item["refs"])
    if model["tasks"]:
        out += ["## 题面逐问对照", "", "题面分组和正文匹配可能不完整。检索不到不等于漏答。", ""]
    for item in model["tasks"]:
        out += [f"### {item['number']}　{safe(item['label'])}（{item['status']}）", ""]
        out += reference(item["requirements"])
        if item.get("answer"):
            out += [safe(item["answer"]), "", "建议　" + safe(item["action"]), ""]
        out += reference(item["refs"])
    out += ["## 逐项复核", ""]
    if not d["findings"]:
        out += ["没有匹配到可报告的规则项。", ""]
    for item in d["findings"]:
        out += [
            f"### {item['status']} · {safe(item['title'])}",
            "",
            pages(item["pages"]),
            "",
            safe(item["proof"]),
            "",
        ]
        if item["source"]:
            out += [f"> 读数与定位　{safe(item['source'])}", ""]
        out += [safe(item["next_step"]), ""]
    if model["visuals"]:
        out += [
            "## 原页图表复核",
            "",
            "表格文字层复核使用印刷值直接比较。其他记录来自模型读图，数值和单位需与原页比对。",
            "",
        ]
        for item in model["visuals"]:
            out += [
                f"### 第 {item['page']} 页　{safe(item['label'])}（{'表格文字层复核' if item.get('origin') == 'table_text' else '图像线索'}）",
                "",
                safe(item["observation"]),
                "",
                "复核　" + safe(item["verify"]),
                "",
            ]
            if item["unconfirmed"]:
                out += ["未在同页摘录中匹配的读数　" + safe("、".join(item["unconfirmed"])), ""]
    if model["panels"]:
        out += ["## 模拟评委与答辩", ""]
        for item in model["panels"]:
            out += [
                f"### {item['dimension']}",
                "",
                safe(item["comment"]),
                "",
                "答辩追问　" + safe(item["question"]),
                "",
                "建议　" + safe(item["action"]),
                "",
            ]
            out += reference(item["refs"])
    elif d["reading_prompts"]:
        out += ["## 规则生成的阅读提示", "", "本节只作为自查提纲，没有生成模型评议。", ""]
        for item in d["reading_prompts"]:
            out += [
                f"### {safe(item['dimension'])}　{pages(item['pages'])}",
                "",
                safe(item["comment"]),
                "",
            ]
            if item["source"]:
                out += [f"> {safe(item['source'])}", ""]
            out += [safe(item["question"]), ""]
    if d["repeated_values"]:
        out += ["## 跨页数字回查", "", "同一读数不代表相同指标或情景。以下列出前十项。", ""]
        for item in d["repeated_values"][:10]:
            out += [
                f"**{safe(item['literal'])}**　{pages(item['pages'])}",
                "",
                f"- 第 {item['pages'][0]} 页　{safe(item['first'])}",
                f"- 第 {item['pages'][-1]} 页　{safe(item['last'])}",
                "",
            ]
    out += [
        "## 逐页索引",
        "",
        "| PDF 页 | 可读字符 | 标题或主题线索 | 图号 | 表号 | 公式编号 |",
        "|---:|---:|---|---|---|---|",
    ]
    for entry in d["page_index"]:
        desc = " · ".join(entry["headings"][:2]) or "、".join(entry["topics"]) or "建议查看原页"
        if entry["ocr"]:
            desc = "图像识别 · " + desc
        ids = [
            "、".join(sorted(set(entry[k]), key=int)) or "—" for k in ("figures", "tables", "equations")
        ]
        out += [f"| {entry['page']} | {entry['chars']} | {safe(desc)} | " + " | ".join(ids) + " |"]
    out += ["", "## 版本核对", "", "论文 SHA-256　" + source["sha256"]]
    if problem:
        out += ["", "题面 SHA-256　" + problem["sha256"]]
    return "\n".join(out) + "\n"


def render_md(a, deep=None):
    return markdown(data(a, deep))


def verify_originals(a):
    for source in (a.doc, a.question):
        if source and source.path and source.sha != filehash(source.path):
            raise ValueError("核查期间 PDF 版本发生变化，请重试。")


def save(a, out, deep=None):
    verify_originals(a)
    out = Path(out).expanduser().resolve()
    out.mkdir(parents=True, exist_ok=True)
    stem = re.sub(r"[^\w.-]+", "_", Path(a.doc.name).stem)[:60] or "paper"
    dest = Path(tempfile.mkdtemp(prefix=f"{stem}-{a.doc.sha[:8]}-", dir=out))
    d = data(a, deep)
    (dest / "全文核验与评委提问.md").write_text(markdown(d), encoding="utf-8")
    (dest / "证据.json").write_text(json.dumps(d, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    from pdf_report import try_render

    try_render(d, dest / "审稿报告.pdf")
    return dest
