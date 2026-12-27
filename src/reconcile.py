"""Reconcile model summaries with independently grounded, page-level checks."""

import re

from evidence import ASK, OK, SKIP, compact
from tables import plan_tables

# Only link a check when the corresponding requirement is explicit. A link
# addresses one aspect of the task and must never certify an entire answer.
PROMPTS = [
    (r"\bone[- ]page (?:recommendation )?letter\b|一页(?:的)?(?:建议)?信", "letter.pages"),
    (r"\bwater\b|供水|用水|补水", "water.capacity"),
    (r"\benvironment(?:al)?\b|\bemissions?\b|环境影响|碳排放", "carbon.power"),
    (
        r"\bscenarios?\b.{0,168}\b(?:delivered|transport|elevator)\b|运输方案|不同运输情景",
        "ideal.duration",
    ),
    (r"\b(?:fail(?:ure)?s?|disruptions?|break|non[- ]ideal)\b|故障|失效", "sensitivity.baseline"),
    (
        r"\b(?:earliest feasible|deadline|shortfall)\b|最早完工|工期下界|交付期限|交付缺口",
        "capacity.deadline",
    ),
    (r"(?:\bcosts?\b|成本|费用).{0,45}(?:\bduration\b|\btime\b|工期|时长)", "frontier.dominated"),
    (r"\b(?:test set|out[- ]of[- ]sample|holdout)\b|测试集|样本外", "validation.reuse"),
]
ABSENCE = re.compile(
    r"(?:全文|论文|文中|作者|原文|文章|报告|该文|该研究)?(?:均|并)?(?:未(?:能)?|没有|缺少|缺乏)"
    r"(?:明确|详细|具体|直接)?(?:提供|涉及|提及|描述|说明|给出|展示|报告|列出|定义|阐明|交代|考虑|包含|讨论|解释|进行|给定|验证)"
)


def scope_claims(task):
    """Avoid inferring absence in the full paper from a few retrieved passages."""
    answer = task.get("answer", "")
    if ABSENCE.search(answer):
        parts = re.split(r"(?<=[。！？])", answer)
        kept = [s for s in parts if s and not ABSENCE.search(s)]
        task["answer"] = "".join(kept) + "仅凭所引摘录尚不能确认该问的全部要求。"
        if task.get("status") == "有对应证据":
            task["status"] = "需补证"


def task_check(a, task):
    q = " ".join(r["text"] for r in task["requirements"])
    for pattern, rule in PROMPTS:
        if not re.search(pattern, q, re.I):
            continue
        matches = a.by(rule)
        if len(matches) != 1:
            continue
        check = matches[0]
        if not check.pages or check.status in (OK, SKIP):
            continue
        return check


def from_table(table, page, a):
    linked = [c for c in a.by("frontier.dominated") if page in c.pages]
    note = "最低费用、最短工期和综合最优可能属于不同方案。请核对可行性、权重与未舍入值。"
    if linked:
        note = linked[0].title + "。请检查两者是否存在表外的可行性或服务水平差异。"
    return {
        "page": page,
        "label": table.caption or table.header,
        "observation": table.summary(),
        "relation": "表格文字层复核",
        "verify": note,
        "status": ASK,
        "unconfirmed": [],
        "origin": "table_text",
    }


CAPTION_ID = re.compile(r"^(figure|fig\.?|table|图|表)\s*(\d{1,3})\s*[:：.、]\s*", re.I)


def native_caption(label, raw):
    """Recover a truncated label only from a unique matching caption on that page."""

    def identity(m):
        kind = "figure" if m[1].lower().startswith("fig") or m[1] == "图" else "table"
        return kind, m[2]

    wanted = CAPTION_ID.match(label)
    if not wanted:
        return label
    candidates = []
    lines = raw.expandtabs().splitlines()
    for i, line in enumerate(lines):
        if len(line) > 720:
            continue
        for col in re.finditer(r"(?:^\s*|[ ]{3,})(\S(?:.*?\S)?)(?=[ ]{3,}|[ ]*$)", line):
            literal = col[1]
            title = CAPTION_ID.match(literal)
            if not title or identity(title) != identity(wanted):
                continue
            # Preserve the column when joining typographical hyphenation.
            if literal.endswith("-") and i + 1 < len(lines):
                x = col.start(1)
                next_col = re.split(r"\s{3,}", lines[i + 1][x:])[0]
                if re.match(r"^[a-z]", next_col) and (x == 0 or lines[i + 1][x - 1 : x].isspace()):
                    literal = literal[:-1] + next_col
            if literal.endswith("-") or len(literal) > 150:
                continue
            original = compact(literal[title.end() :]).casefold()
            selected = label[wanted.end() :].strip(" …").casefold()
            if len(selected) >= 5 and original.startswith(selected):
                # If the title is already a complete sentence, do not append
                # the first line of a multi-line caption paragraph.
                if original[len(selected) :].startswith(". "):
                    return label
                candidates.append(compact(literal))
    return candidates[0] if len(candidates) == 1 else label


def polish_visual(item, raw):
    label = item.get("label", "")
    recovered = native_caption(label, raw)
    if recovered != label:
        item.update(label=recovered, caption_source="text")
    # Text ending at a schema limit can stop mid-word. Keep the original page
    # and follow-up question, but never invent the rest of a missing sentence.
    if item.get("observation", "").endswith("…"):
        item.update(
            observation="图像描述未生成完整，已省略。请按页码核对原图。", unconfirmed=[], incomplete=True
        )


def reconcile(a, result):
    for task in result["tasks"][:18]:
        check = task_check(a, task)
        if check:
            numbers = "、".join(map(str, check.pages))
            task.update(
                rule_id=check.rule,
                rule_pages=check.pages,
                status=check.status,
                answer=f"本问的重点核验（论文第 {numbers} 页）　{check.proof}",
                action=check.next_step,
            )
        else:
            scope_claims(task)

    # One clearly identified table on a reviewed page takes precedence over
    # free-form visual ranking. Do not conflate multiple tables on one page.
    seen = {v["page"]: v for v in result["visuals"]}
    cov = result["coverage"]
    for page in cov["visual_pages"]:
        options = list(plan_tables(a.doc.pages[page]))
        if len(options) != 1:
            if page in seen:
                polish_visual(seen[page], a.doc.pages[page])
            continue
        seen[page] = from_table(options[0], page, a)
        if page in cov.get("visual_skipped", []):
            cov["visual_skipped"].remove(page)
    result["visuals"] = [seen[k] for k in sorted(seen)]
    cov["table_pages"] = [p for p in sorted(seen) if seen[p].get("origin") == "table_text"]

    # Do not keep a speculative model paraphrase that reverses the direction
    # of an implication we can directly test with a counterexample.
    for item in result["reviews"]:
        for check in a.by("logic.optimality"):
            if any(
                ref["page"] in check.pages
                and re.search(r"local(?:ly)?\s+optim|局部最优", ref["text"], re.I)
                for ref in item["refs"]
            ):
                item.update(
                    title=check.title, reason=check.proof, action=check.next_step, rule_id=check.rule
                )
                break
    for group, key in (("reviews", "reason"), ("panels", "comment")):
        for item in result[group]:
            if item.get("action", "").startswith("建议") and len(item["action"]) > 8:
                item["action"] = item["action"][2:].lstrip(" ：")
            if ABSENCE.search(item.get(key, "")) and not item[key].startswith("仅就所引摘录"):
                item[key] = "仅就所引摘录而言，" + item[key]
            if group == "reviews" and ABSENCE.search(item.get("title", "")):
                item["title"] = item["topic"] + "的证据是否充分？"
    return result
