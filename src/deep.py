"""Multi-pass local review. The model never selects a status in the arithmetic ledger."""

import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from corpus import Search, chunks, excerpts, task_groups
from evidence import ASK, CONFLICT, LIMIT, compact
from local_model import LocalModel, array, choice, obj, string
from reconcile import CAPTION_ID, reconcile
from sensitivity import inspect_grid

DIMENSIONS = ["建模", "创新", "论证", "表达"]
TOPICS = ["可行性", "假设边界", "基准对照", "数据与验证", "敏感性", "结论一致性", "表达"]
NO_REF = "无"
REPEATED_CHAR = re.compile(r"([^\s\d])(?:\s+\1){6,}")
QUANTITY_GAP = re.compile(
    r"(?:大约|约为|约|将近|达到|至少|多达|降至|升至|超过|低于|高于|增加了|减少了)\s+"
    r"(?:个(?!体|人)|名(?!义)|位(?!置)|件|套|辆|公斤|千克|吨|公里|人次|万人|日游客|游客|小时|分钟|万元|美元|"
    r"个百分点|百分比(?=时|后|[，。？！]|$)|[%％])"
)
NUMERIC_TARGET = re.compile(
    r"[％%]|[百千万]分之|[零〇一二两三四五六七八九十百千万亿半]+(?:个百分点|成|倍|小时|天|万元|美元|吨|公里)"
)
CITATION = (
    "先从摘录中选证据编号，首选直接陈述事实或结论的句子，不能选页眉、页脚、目录或只有标题的行。"
    "第一编号是被评议的原句，第二编号供交叉对照，无需对照填“无”。"
    "评语只写方法与逻辑，不复述数据，不使用阿拉伯数字、页码、编号、分数或网址。"
    "不要把没有检索到的内容说成全文缺失。每个文本字段用一句完整的短句，不加编号。"
)
FIND_INSTRUCTIONS = (
    "通读本段，以答辩评委身份选出最多三个值得进行反例测试的不同主张。"
    "优先检查约束可行性、样本独立性、测试集是否参与调参、结论跨情景外推、"
    "是否用相关性断言因果、模型与简单基线对比的公平性。跳过已完成的数值核算。"
    "请同时选择支持该主张的证据或与之存在张力的原文。宁缺毋滥。不要输出相似的摘录组合。"
    "按对结论的影响从高到低排列。" + CITATION
)
TASK_INSTRUCTIONS = (
    "对于给出的每一问题面，逐项评估论文摘录是否回应其决策要求。"
    "label 用中文概括题面要求，不超过二十个字。选最直接的论文摘录。"
    "answer 先说明论文具体做法，再说未能确认的部分。action 指出如何检验或补足。"
    "只要选中了论文摘录就用“有对应证据”或“需补证”。完全不相关才用“暂未定位”，编号用“无”。" + CITATION
)
JUDGE_INSTRUCTIONS = (
    "依据同一篇论文的多处原文，模拟数学建模竞赛评委。对各维度选不同的关键原句供下一轮分析。"
    "建模选假设、变量、机制或约束，创新选作者贡献、改进方法和基准对比，"
    "论证选检验、数据与稳健性，表达对照摘要、结论或建议。每个维度优先选两句相互补充的原文。" + CITATION
)
FOCUSED = (
    "只依据给出的原句，写一条具体的数学建模审稿意见。用‘原文声称’与‘建议验证’区分事实和推论。"
    "不得假设展示的摘录等于整篇论文，禁止断言论文没有做某项工作。不得虚构具体数值和比较结果。"
    "只针对所引原句提出可以实际检验的条件或反例。变量仍可沿用，避免另造数值。"
    "每个字段最多一句完整中文，不加清单符号。"
)
IMAGE_INSTRUCTIONS = (
    "以论文原页图像为主，对照同页文字。只读图或表，重点找标注、轴、图例、表头、"
    "单位或曲线与正文结论的关系。label 写图表名称，observation 写能直接看到的内容，"
    "verify 提一个有针对性的核实问题。看不清就标为“无法辨读”，禁止猜数或自行换算。忽略二维码、标志、水印、广告与身份信息，无数据图表的页面一律选择无法辨读。"
    "一页可有多图，只选最影响结论的一处。每字段一句，五十字以内。英文名称逐字照抄同页文字。若有表格，优先比较行列间的相对关系。"
)


def page_image(path, n, size=1350):
    tool = shutil.which("pdftoppm")
    if not tool:
        raise ValueError("未找到 pdftoppm，无法渲染 PDF 原页。")
    result = subprocess.run(
        [
            tool,
            "-scale-to",
            str(size),
            "-f",
            str(n),
            "-l",
            str(n),
            "-singlefile",
            "-png",
            str(Path(path).resolve()),
        ],
        capture_output=True,
        timeout=35,
    )
    if result.returncode or not result.stdout.startswith(b"\x89PNG"):
        raise ValueError("原页无法渲染，请检查 PDF 权限或损坏情况。")
    return result.stdout


def visual_pages(a):
    """Inspect caption pages, sparse scans and pages with large embedded images."""
    found = {r["page"] for r in a.index if r["figures"] or r["tables"] or r["ocr"] or r["chars"] < 24}
    for p, raw in a.doc.pages.items():
        if re.search(
            r"(?im)^[ \t]*(?:fig(?:ure)?\.?|图|表|table)\s*[\d一二三四五六七八九十]+(?:\s|[.：:、])", raw
        ):
            found.add(p)
    tool = shutil.which("pdfimages")
    if tool and a.doc.path:
        try:
            result = subprocess.run(
                [tool, "-list", str(a.doc.path.resolve())], capture_output=True, timeout=20
            )
            for line in result.stdout.decode(errors="replace").splitlines():
                cells = line.split()
                if len(cells) < 5 or cells[2] != "image":
                    continue
                p, width, height = map(int, [cells[0], cells[3], cells[4]])
                if min(width, height) >= 140 and width * height >= 65000:
                    found.add(p)
        except (ValueError, OSError, subprocess.SubprocessError):
            pass
    return sorted(found.intersection(a.doc.pages) - set(a.facts.get("ai", {}).get("pages", [])))


def clean(s, limit=300):
    if not isinstance(s, str):
        raise ValueError("期望文本。")
    s = compact(s)
    if not s or len(s) > limit or re.search(r"https?://|<\||<[/!a-zA-Z]|[\x00-\x08]", s):
        raise ValueError("模型输出异常。")
    return s


def digits(s):
    return set(re.findall(r"(?<![\d.])\d+(?:\.\d+)?", re.sub(r"(?<=\d),(?=\d{3})", "", s)))


def qualitative(schema):
    """Retry without numeric assertions (e.g., an unsupported hypothetical rate)."""
    text = {"type": "string", "pattern": r"^[^0-9<>≈=％%]{1,110}$"}
    return obj(
        **{
            k: text if v.get("type") == "string" and "enum" not in v else v
            for k, v in schema["properties"].items()
        }
    )


def get_refs(entry, rows, allow_empty=False):
    by_id = {r.id: r for r in rows}
    refs = []
    for field in ("ref", "other"):
        rid = entry.get(field, NO_REF)
        if rid == NO_REF:
            continue
        if rid not in by_id:
            raise ValueError("来源不在本轮摘录内。")
        if by_id[rid] not in refs:
            refs.append(by_id[rid])
    if not refs and not allow_empty:
        raise ValueError("缺少定位。")
    return [r.export() for r in refs]


def checked(fields, raw, refs, extra=""):
    data = {key: clean(raw[key]) for key in fields}
    # A real excerpt ID does not prove that the interpretation follows from it.
    # Discard assertions that introduce even a single new Arabic numeral.
    basis = " ".join(r["text"] for r in refs) + " " + extra
    if digits(" ".join(data.values())) - digits(basis):
        raise ValueError("数字未能在所引证据中定位。")
    return data


def prior_checks(a, selected=None):
    output = []
    for item in a.checks:
        if item.status not in (CONFLICT, LIMIT, ASK):
            continue
        if selected is None or set(item.pages).intersection(selected):
            output.append(f"{item.status} · {item.title}")
    return "\n".join(output[:8])[:1350]


def minimal_tasks(a):
    return [
        {
            "number": i,
            "requirements": [r.export() for r in group],
            "label": f"题面第 {i} 项",
            "status": "未进行语义对照",
            "refs": [],
        }
        for i, group in enumerate(task_groups(a.question), 1)
    ]


def blank(a, mode):
    return {
        "mode": mode,
        "engine": "",
        "state": "rules" if mode == "rules" else "pending",
        "tasks": minimal_tasks(a),
        "reviews": [],
        "panels": [],
        "visuals": [],
        "warnings": [],
        "coverage": {"text_pages": [], "visual_candidates": [], "visual_pages": [], "rejected": 0},
    }


def candidates(rows):
    return [
        r
        for r in rows
        if len(r.text) >= 10
        and len(set(r.text.lower())) >= 6
        and not re.search(
            r"关注数学模型|MATHmodels$|^(?:Team\s*#|Page \d+\s+(?:of|/)|©|Fictional exercise)|PAGE \d+$|(?:\. ){5,}",
            r.text,
            re.I,
        )
    ]


def lines(rows):
    return "\n".join(r.line() for r in rows)


def anchors(rows, allow_empty=False):
    ids = [r.id for r in rows]
    return {"ref": choice(ids + ([NO_REF] if allow_empty else [])), "other": choice([NO_REF] + ids)}


def make_panels(rows, reviews, search):
    picked = {ref["id"] for item in reviews for ref in item["refs"]}
    for q in (
        "assumptions constraints subject to capacity 假设 约束 目标函数",
        "baseline comparison novel benchmark contribution ablation 对照 创新 消融 改进",
        "sensitivity robustness validation data correlation test error 验证 检验 敏感性 误差",
        "conclusion summary recommend findings results decision 结论 建议 摘要",
    ):
        picked.update(r.id for r in search.find(q, 6))
    chosen = [r for r in rows if r.id in picked]
    if not chosen or len(rows) <= 55:
        chosen = candidates(rows)[:55]
    return chosen


class Reviewer:
    def __init__(self, a, engine, progress):
        self.a = a
        self.engine = engine
        self.progress = progress
        self.rows = excerpts(a.doc)
        self.search = Search(candidates(self.rows))
        self.selections = []
        self.result = blank(a, "deep")
        self.result.update(engine=engine.name)
        self.coverage = self.result["coverage"]

    def warn(self, msg):
        if msg not in self.result["warnings"]:
            self.result["warnings"].append(msg)

    def reject(self):
        self.coverage["rejected"] += 1

    def identify_tasks(self):
        if not self.a.question or self.result["tasks"]:
            return
        qrows = excerpts(self.a.question, "Q")
        for batch in chunks(qrows):
            use = [r for r in batch if len(r.text) >= 8]
            if not use:
                continue
            schema = obj(deliverables=array(choice(r.id for r in use), 12))
            try:
                raw = self.engine.ask(
                    "只选择直接要求参赛者完成具体建模任务或提交决策建议的原句编号。"
                    "跳过背景、通用篇幅规范、数据和术语解释。没有要求就用空数组。",
                    lines(batch),
                    schema,
                    budget=250,
                )
                for row in use:
                    if row.id in raw["deliverables"]:
                        n = len(self.result["tasks"]) + 1
                        self.result["tasks"].append(
                            dict(
                                number=n,
                                requirements=[row.export()],
                                label=f"题面摘录 {n}",
                                refs=[],
                                status="待对照",
                            )
                        )
            except (ValueError, KeyError, TypeError, RuntimeError):
                self.warn("部分题面条目无法自动划分。")
        if not self.result["tasks"]:
            self.warn("未定位到明确的分问。未据此判定缺答。")

    def inspect(self, batch):
        usable = candidates(batch)
        if not usable:
            pages = {r.page for r in batch}
            # A page can span several chunks. A tail made solely of repeated
            # letters is not a missing page if its substantive text was read.
            if pages.issubset(self.coverage["text_pages"]) and all(
                REPEATED_CHAR.fullmatch(r.text) for r in batch
            ):
                prior = self.coverage.get("repeated_text_pages", [])
                self.coverage["repeated_text_pages"] = sorted(set(prior) | pages)
                return
            self.warn(f"论文第 {batch[0].page} 页附近没有足够文字供语义审查。")
            return
        schema = obj(reviews=array(obj(**anchors(usable), topic=choice(TOPICS)), 3))
        tasks = "\n".join(item["requirements"][0]["text"][:180] for item in self.result["tasks"])[:1500]
        context = prior_checks(self.a, {r.page for r in batch})
        material = f"题面要求摘录：\n{tasks or '无'}\n已经单独完成的数值或格式检查，请跳过这些问题：\n{context or '无'}\n论文原文：\n{lines(batch)}"
        result = self.engine.ask(FIND_INSTRUCTIONS, material, schema, budget=400)
        if not isinstance(result["reviews"], list):
            raise ValueError("审读结果无效。")
        for item in result["reviews"]:
            try:
                refs = get_refs(item, usable)
                if item["topic"] not in TOPICS:
                    raise ValueError()
                chosen = {r["id"] for r in refs}
                if any(chosen & {r["id"] for r in x["refs"]} for x in self.selections):
                    continue
                self.selections.append(dict(topic=item["topic"], refs=refs))
            except (ValueError, TypeError, AttributeError, KeyError):
                self.reject()
        self.coverage["text_pages"].extend(r.page for r in batch)

    def compare(self, tasks):
        texts, schemas, mapping = [], {}, {}
        for i, task in enumerate(tasks):
            key = f"T{i + 1}"
            q = " ".join(ref["text"] for ref in task["requirements"])
            retrieved = self.search.find(q, 10)
            # Include independent evidence from the full-text first pass.
            focus = {r["id"] for item in self.result["reviews"] for r in item["refs"]}
            pool = list(dict.fromkeys(retrieved + [r for r in self.rows if r.id in focus][:8]))
            if len(self.rows) <= 55:
                pool = candidates(self.rows)
            if not pool:
                task["status"] = "暂未定位"
                continue
            texts.append(f"问题 {key}：{q}\n候选原文：\n{lines(pool)}")
            mapping[key] = (task, pool, q)
            schemas[key] = obj(
                label=string(45),
                **anchors(pool, True),
                status=choice(["有对应证据", "需补证", "暂未定位"]),
                answer=string(115),
                action=string(95),
            )
        if not schemas:
            return
        result = self.engine.ask(
            TASK_INSTRUCTIONS, "\n\n".join(texts), obj(**schemas), budget=320 * len(schemas) + 90
        )
        for key, (task, pool, q) in mapping.items():
            try:
                raw = result[key]
                status = raw["status"]
                if status not in ("有对应证据", "需补证", "暂未定位"):
                    raise ValueError()
                refs = get_refs(raw, pool, allow_empty=status == "暂未定位")
                fields = checked(["label", "answer", "action"], raw, refs, q)
                self.repair_quantities(fields, refs)
                if refs and status == "暂未定位":
                    status = "需补证"
                if not refs:
                    fields["answer"] = "在此次检索的摘录中未找到直接回应，不能据此判断漏答。"
                if refs and not self.supported(refs, fields["answer"]):
                    fields["answer"] = "能定位到相关表述。所选摘录不足以判断这项要求是否已完整回应。"
                    fields["action"] = "按题面逐个列出需要交付的决策、结果及其验证位置。"
                    status = "需补证"
                task.update(fields, status=status, refs=refs)
            except (KeyError, ValueError, TypeError, AttributeError):
                self.reject()
                task["status"] = "未通过证据校验"

    def focused(self, refs, topic, panel=False):
        material = "\n".join(r["text"] for r in refs)
        prompt = FOCUSED + f"本次只评议“{topic}”。"
        if panel:
            prompt += (
                "comment 先说原句具体做法，再说明适用边界或局限；question 提出能检验主张的答辩问题；"
                "action 给一条作者可直接实施的修改建议。创新要问相对基线的增量，表达要问决策者能否照做。"
            )
            schema = obj(comment=string(125), question=string(98), action=string(108))
        else:
            prompt += (
                "判断原句本身能否提出实质性问题。title 只用十六个字以内概括问题，reason 给出改变结果的条件或机制，"
                "action 给一项具体的对照实验、反例测试或修订办法。若原句包含可检验的假设、验证方法或结论，kind 选“具体主张”。仅有目录或零散符号时选“无主张”。"
            )
            schema = obj(
                title=string(45),
                reason=string(140),
                action=string(115),
                kind=choice(["具体主张", "无主张"]),
            )
        raw = self.engine.ask(prompt, material, schema, budget=460)
        if not panel and raw.get("kind") != "具体主张":
            return None
        keys = ["comment", "question", "action"] if panel else ["title", "reason", "action"]
        try:
            fields = checked(keys, raw, refs)
        except ValueError:
            # Retry with just the quoted passages; never quietly fall back to stock opinions.
            raw = self.engine.ask(
                prompt + "请避免使用任何数字、字母编号、具体实验读数或未出现的专名。用条件句提问。",
                material,
                qualitative(schema),
                budget=460,
            )
            if not panel and raw.get("kind") != "具体主张":
                return None
            fields = checked(keys, raw, refs)
        self.repair_quantities(fields, refs)
        return fields

    def supported(self, refs, claim):
        # Fresh context, no access to the previous generation or hidden document state.
        # This is a second model pass, NOT an independent proof of correctness.
        prompt = """你是双语事实核对员。核对候选意见对原句的转述有没有明确的事实冲突。回答 verdict，A 表示没有明确冲突，B 表示有明确冲突。只判断意见中的事实前提，合理质疑和条件句无需原文直接说过。区分包裹数量、单台频率与设备总数。禁止把原稿自身逻辑问题算成转述冲突。
例子：原句“Each of six trucks carries a crate.”，意见“只有一辆车在运货”，选 B，因为运输数量不是车辆数。
例子：原句“Each of six trucks carries a crate.”，意见“若一辆车损坏，会少运一个箱子”，选 A，这是依据原句的条件推论。
用简短中文写出两者相同或矛盾的具体部分（comparison），再做选择。"""
        material = "原句：" + "\n".join(r["text"] for r in refs) + "\n候选意见：" + claim
        schema = obj(comparison=string(88), verdict=choice(["A", "B"]))
        verdict = self.engine.ask(prompt, material, schema, budget=280)
        if verdict["verdict"] != "A":
            self.coverage["screened"] = self.coverage.get("screened", 0) + 1
            return False
        return True

    def develop(self):
        order = {"可行性": 0, "数据与验证": 1, "结论一致性": 2}
        ranked = sorted(self.selections, key=lambda s: order.get(s["topic"], 3))
        # Select at least one focus per distinct topic before filling remaining slots.
        by_topic = {}
        for row in ranked:
            by_topic.setdefault(row["topic"], row)
        picked = list(by_topic.values())
        picked += [r for r in ranked if r not in picked]
        if len(picked) > 9:
            self.coverage["unexpanded"] = len(picked) - 9
        for i, row in enumerate(picked[:9]):
            self.progress(self.percent, f"检验原文主张与反例（{i + 1}/{min(9, len(picked))}）")
            try:
                fields = self.focused(row["refs"], row["topic"])
                if fields and self.supported(row["refs"], fields["reason"]):
                    if len(fields["title"]) >= 40:
                        fields["title"] = row["topic"] + "的适用条件"
                    self.result["reviews"].append(dict(**row, **fields, status=ASK))
            except (ValueError, KeyError, TypeError, AttributeError):
                self.reject()

    def repair_quantities(self, fields, refs):
        """Re-read facts from the source. Never invent a threshold for a proposed test."""
        for key, text in fields.items():
            if not QUANTITY_GAP.search(text):
                continue
            if not refs:
                raise ValueError("数量缺少原文。")
            material = "\n".join(r["text"] for r in refs)
            if key == "comment":
                prompt = (
                    "请只用一句中文准确转述所引原文中的决策建议或模型做法。保留原文给出的具体数量、"
                    "时间口径和单位，不写没有出处的数，不推算。不确定的数量就整段省略，不要留空。"
                )
                schema = obj(comment=string(110))
            else:
                prompt = (
                    "对照所引原文，将待改写的文字写成一句完整的中文，保留原意和句子用途。"
                    "不要填入任何具体数值或假设阈值。若是检验建议，说明改变哪个变量、比较什么结果。"
                    "不要输出百分比。"
                )
                # Remove the malformed fragment so it cannot be echoed. Only
                # hypothetical tests may turn a missing limit into a variation.
                test = key in ("action", "question")
                draft = QUANTITY_GAP.sub("发生变化" if test else "（数量待核）", text)
                role = {"action": "建议", "question": "问题"}.get(key, "评议")
                material = f"原句：{material}\n待改写的{role}：{draft}"
                schema = obj(**{key: {"type": "string", "pattern": "^[一-龥，、。？！“”]{8,85}$"}})
            raw = self.engine.ask(prompt, material, schema, budget=280)
            revised = checked([key], raw, refs)[key]
            if QUANTITY_GAP.search(revised) or (
                key != "comment"
                and (
                    not re.fullmatch(schema["properties"][key]["pattern"], revised)
                    or NUMERIC_TARGET.search(revised)
                    or "数量待核" in revised
                )
            ):
                raise ValueError("数量转述未完成。")
            fields[key] = revised

    def panel(self):
        rows = make_panels(self.rows, self.result["reviews"], self.search)
        if not rows:
            self.warn("没有足够原文支持四维评议。")
            return
        schema = obj(**{dim: obj(**anchors(rows)) for dim in DIMENSIONS})
        raw = self.engine.ask(JUDGE_INSTRUCTIONS, lines(rows), schema, budget=360)
        for dim in DIMENSIONS:
            self.progress(self.percent, f"模拟评议 · {dim}")
            try:
                refs = get_refs(raw[dim], rows)
                fields = self.focused(refs, dim, panel=True)
                if not self.supported(refs, fields["comment"]):
                    retry = self.engine.ask(
                        FOCUSED + f"从{dim}角度提问。comment 只复述原句中已知事实，不讨论缺失。"
                        "question 是一个答辩问题，action 是可执行的改稿建议。禁止推测作者意图。",
                        "\n".join(r["text"] for r in refs),
                        qualitative(obj(comment=string(95), question=string(92), action=string(92))),
                        budget=420,
                    )
                    fields = checked(["comment", "question", "action"], retry, refs)
                    self.repair_quantities(fields, refs)
                    if not self.supported(refs, fields["comment"]):
                        self.reject()
                        continue
                self.result["panels"].append(dict(dimension=dim, **fields, refs=refs))
            except (KeyError, TypeError, ValueError, AttributeError):
                self.reject()

    def reread(self, raw, image):
        """One short second look at the same figure if the first caption was cut off."""
        observation = clean(raw["observation"])
        if (
            len(observation) < 130 or observation.endswith(("。", "！", "？"))
        ) and not observation.endswith("…"):
            return
        if raw.get("relation") == "无法辨读":
            return
        try:
            label = clean(raw["label"])
            mark = CAPTION_ID.match(label)
            if mark:
                kind = "表" if mark[1].lower() in ("表", "table") else "图"
                label = f"{kind} {mark[2]}"
            item = self.engine.ask(
                "只观察指定图形的横轴、纵轴和点或线的形状。用一句完整中文说明图中可直接观察的趋势，"
                "禁止猜数，禁止重复英文名。若无法辨认就写无法确定图中趋势。",
                "只看" + label,
                obj(observation={"type": "string", "pattern": "^[一-龥，、]{8,54}。$"}),
                image=image,
                budget=190,
            )
            replacement = clean(item["observation"], 76)
            if (
                replacement.endswith("。")
                and 8 <= len(replacement) < 76
                and not re.search(r"无法(?:确定|辨读|辨认)", replacement)
                and not digits(replacement)
            ):
                raw["observation"] = replacement
                return
        except (ValueError, KeyError, TypeError, RuntimeError, OSError):
            pass
        raw["observation"] = observation.rstrip("…") + "…"

    def inspect_figure(self, p):
        schema = obj(
            label=string(65),
            observation=string(132),
            relation=choice(["需核对", "图示线索", "无法辨读"]),
            verify=string(110),
        )
        excerpt = compact(self.a.doc.ocr.get(p, self.a.doc.pages[p]))[:3000]
        with tempfile.TemporaryDirectory(dir=self.temp_root, prefix="page-") as tmp:
            image = Path(tmp) / "page.png"
            image.write_bytes(page_image(self.a.doc.path, p, 1344))
            raw = self.engine.ask(
                IMAGE_INSTRUCTIONS, "同页文字供定位：\n" + excerpt, schema, image=image, budget=520
            )
            self.reread(raw, image)
        fields = {key: clean(raw[key]) for key in ("label", "observation", "relation", "verify")}
        self.coverage["visual_pages"].append(p)
        if fields["relation"] == "无法辨读" or re.search(r"二维码|水印|QR code", fields["label"], re.I):
            self.coverage.setdefault("visual_skipped", []).append(p)
            return
        unmatched = digits(fields["observation"]) - digits(excerpt)
        table = [r for r in self.a.by("frontier.dominated") if p in r.pages]
        if table:
            fields["verify"] = table[0].title + "。两者是否存在表外的可行性或服务水平差异？"
        self.result["visuals"].append(dict(page=p, **fields, status=ASK, unconfirmed=sorted(unmatched)))

    def run(self, temp_root=None, visual=True):
        self.temp_root = temp_root
        self.progress(14, "拆分题面要求，建立原文索引")
        self.identify_tasks()
        batches = list(chunks(self.rows))
        tasks = self.result["tasks"]
        if len(tasks) > 18:
            self.warn("识别到超过 18 个候选任务，只对照前 18 项。")
        if visual:
            self.coverage["visual_candidates"] = visual_pages(self.a)
        figures = self.coverage["visual_candidates"]
        steps = []
        for batch in batches:
            label = f"精读论文第 {batch[0].page}–{batch[-1].page} 页"
            steps.append((label, self.inspect, batch))
        steps.append(("核实可反驳的主张", self.develop, None))
        for i in range(0, min(len(tasks), 18), 3):
            steps.append(
                (f"对照题面第 {i + 1}–{min(i + 3, len(tasks))} 项", self.compare, tasks[i : i + 3])
            )
        for p in figures:
            steps.append((f"核对第 {p} 页原图与正文", self.inspect_figure, p))
        steps.append(("形成建模、创新、论证和表达评议", self.panel, None))
        failures = 0
        for i, (title, fn, arg) in enumerate(steps):
            self.percent = 16 + int(80 * i / len(steps))
            self.progress(self.percent, title)
            try:
                fn() if arg is None else fn(arg)
                failures = 0
            except (
                ValueError,
                KeyError,
                AttributeError,
                TypeError,
                RuntimeError,
                OSError,
                subprocess.SubprocessError,
            ) as exc:
                self.warn(f"{title}未完成（{type(exc).__name__}），该部分请查原页。")
                failures += 1
                if failures >= 3:
                    self.warn("连续三个步骤失败，已停止模型推理。")
                    break
        self.coverage["text_pages"] = sorted(set(self.coverage["text_pages"]))
        if self.coverage["rejected"]:
            self.warn(f"有 {self.coverage['rejected']} 条模型结果未通过引用、数字或格式检查，已舍弃。")
        if not visual:
            self.warn("本次未启用图像复核。")
        success = any(self.result[k] for k in ("reviews", "panels", "visuals"))
        self.result["state"] = ("partial" if self.result["warnings"] else "done") if success else "failed"
        if success and visual and self.a.allow_ocr:
            try:
                grid = inspect_grid(self.a, temp_root)
                if grid:
                    self.coverage["grid_pages"] = [grid]
            except (ValueError, OSError, KeyError, TypeError, subprocess.SubprocessError):
                self.warn("未完成敏感性网格的额外 OCR 对照，未据此作判断。")
                self.result["state"] = "partial"
        if success:
            self.progress(97, "复核表格排序，核对逐问结论与证据")
            reconcile(self.a, self.result)
        return self.result


def analyze(a, mode="deep", progress=lambda *_: None, temp_root=None, visual=True, engine=None):
    if mode not in ("rules", "deep"):
        raise ValueError("未知审稿模式。")
    if mode == "rules":
        return blank(a, mode)
    progress(10, "校验并加载本机视觉模型")
    try:
        if engine is None:
            engine = LocalModel()
        return Reviewer(a, engine, progress).run(temp_root=temp_root, visual=visual)
    except Exception as exc:
        result = blank(a, mode)
        result.update(
            state="failed",
            warnings=[
                f"模型深审未完成（{type(exc).__name__}）。保留规则核查。请检查安装和可用内存，运行本机诊断后重试。"
            ],
        )
        return result
