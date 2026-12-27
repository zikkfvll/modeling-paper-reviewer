"""Narrow method checks. Counterexamples test implications, not the reported solution."""

import re

from evidence import ASK, compact

# Look for explicit reuse of the same test sample. Reject negation, examples and
# instructions to avoid leakage. Adjacency alone does not imply identical splits.
TUNING = re.compile(
    r"\b(?:we\s+)?(?:selected|chose|tuned|optimized|picked)\b[^.;!?]{0,100}?"
    r"\b(?:on|using|with|based on)\s+(?:the |our )?test set\b[. ]{1,4}"
    r"[^.;!?]{0,65}?\b(?:same|identical)\s+test set\b[^.;!?]{0,95}"
    r"\b(?:final|unbiased|accuracy|performance|error|report(?:ed)?)\b[^.;!?]{0,40}"
    r"|(?:在|通过|用|基于)(?:同一)?测试集[^。！？]{0,55}(?:选择|确定|调整|调优|挑选|筛选)"
    r"[^。！？]{0,18}(?:参数|阈值|模型)[。，；,][^。！？]{0,40}(?:同一|相同|该)测试集"
    r"[^。！？]{0,45}(?:报告|评估|检验|准确率|误差|性能|精度)[^。！？]{0,34}",
    re.I,
)
NEGATE = re.compile(
    r"\b(?:never|not|avoid|hypothetical|example|instead|different|separate|disjoint)\b|"
    r"并未|没有|避免|反例|假如|不应|未用|不使用|另一个|相互独立|不同的",
    re.I,
)
CAUSAL = re.compile(
    r"(?:(?:correlation|association)(?: coefficient)? (?:alone |itself )?"
    r"(?:proves|establishes|demonstrates) (?:a )?(?:causal relationship|causality)"
    r"|(?:仅凭|仅根据|只凭)?(?:相关性|相关系数)(?:就|即可|可以|足以|已经|直接)?(?:证明|确定|推出)(?:了)?(?:因果关系|因果性))",
    re.I,
)


def method_checks(a):
    for page, raw in a.doc.pages.items():
        if page >= min(a.facts.get("ai", {}).get("pages", []), default=len(a.doc.pages) + 1):
            break
        s = compact(raw)
        for rule, pattern in (("validation.reuse", TUNING), ("claim.causal", CAUSAL)):
            for m in pattern.finditer(s):
                context = s[max(0, m.start() - 55) : m.end() + 45]
                if NEGATE.search(context):
                    continue
                if rule == "validation.reuse":
                    a.add(
                        rule,
                        ASK,
                        [page],
                        "测试集可能同时用于选参与最终评估",
                        "在同一批数据上挑出表现最好的参数，再用这批数据报告误差，会把选择过程带来的偶然优势计入成绩。",
                        "列出调参集与最终测试集的样本编号。冻结参数后，在未参与选择的数据上重算误差，并与现值对照。",
                        m[0],
                    )
                else:
                    a.add(
                        rule,
                        ASK,
                        [page],
                        "相关性不足以单独确认因果方向",
                        "共同原因和反向作用都可能产生相同的相关信号。仅依据相关程度无法排除这两种解释。",
                        "明确干预与对照，列出识别假设和混杂变量。若数据只支持关联，收窄结论。",
                        context,
                    )


OPTIMALITY = re.compile(
    r"(?:local(?:ly)?\s+optim(?:al|a|um|al solution)\b.{0,55}?"
    r"(?:is|are|implies?|equals?|hence|therefore|must be|will be)\s+"
    r"(?:also\s+)?(?:the |a )?global(?:ly)?\s+optim(?:al|a|um)\b"
    r"|局部最优(?:解|点)?(?:因此|也|必然|一定|就|即|等价于|是|为|等于|可视为){1,5}(?:一个)?全局最优)",
    re.I,
)
ASSUMED_AWAY = re.compile(
    r"(?:(?:disturbance|shock|uncertaint|random|external|interference|fluctuation).{0,108}"
    r"(?:neglect|ignor|exclud|absent|remov)|(?:neglect|ignor|exclud|without|remov|no )"
    r".{0,75}(?:shock|disturbance|interference|uncertaint|random|fluctuation|external)"
    r"|(?:忽略|不考虑|排除|没有|去除).{0,26}(?:随机|不确定性|扰动|干扰|冲击|外部因素))",
    re.I,
)
QUALIFIED = re.compile(
    r"convex|concav|unimodal|counterexample|does not|cannot|非凸|凸性|凸优化|凸函数|凹函数|单峰|不能|不足以|并非|不代表|不意味着",
    re.I,
)


def supporting_sentence(text, match):
    """Keep nearby premises intact and avoid chopping English words at fixed offsets."""
    stop = re.compile(r"[。！？]|[.!?](?:\s+|$)")
    left = max(0, match.start() - 145)
    prior = list(stop.finditer(text, left, match.start()))
    if prior:
        left = prior[-1].end()
    elif left and text[left - 1].isascii() and text[left - 1].isalnum():
        space = text.find(" ", left, match.start())
        if space != -1:
            left = space + 1
    after = stop.search(text, match.end())
    right = after.end() if after else len(text)
    snippet = text[left:right].strip()
    if len(snippet) > 200:
        snippet = snippet[:195].rstrip()
        if " " in snippet[-22:]:
            snippet = snippet.rsplit(" ", 1)[0]
        snippet += "…"
    return snippet


def optimality(a):
    for p, raw in a.doc.pages.items():
        if p >= min(a.facts.get("ai", {}).get("pages", []), default=len(a.doc.pages) + 1):
            break
        s = compact(raw)
        for m in OPTIMALITY.finditer(s):
            fragment = s[max(0, m.start() - 190) : m.end() + 75]
            if not ASSUMED_AWAY.search(fragment) or QUALIFIED.search(fragment) or NEGATE.search(fragment):
                continue
            a.add(
                "logic.optimality",
                ASK,
                [p],
                "排除扰动能否保证全局最优？",
                "若唯一依据是没有外部扰动，考虑在 [0, 5] 上最大化 "
                "F(x) = max{1 − (x − 1)², 2 − (x − 4)²}。"
                "在 x = 1 附近第一支更大，F(1) = 1 是严格局部极大值。"
                "但 F(4) = 2，比它高 1。这个确定性反例只反驳一般推论，不能证明原方案次优。",
                "若求最大值，可证明可行域凸且目标凹，或给出全局上界与当前解的差距。否则将表述限定为已找到的可行解。",
                supporting_sentence(s, m),
            )


HEATMAP = re.compile(
    r"\bheat\s*map(?:\s*\([^)]{1,45}\))?\s+(?:clearly\s+)?"
    r"(?:confirms?|proves?|demonstrates?|establishes?)\s+(?:the(?:ir)?\s+)?"
    r"(?:statistical\s+)?independence\b"
    r"|热(?:力|度)?图(?:的(?:横纵|水平|垂直)?分层)?(?:直接|清楚地|就|即可|可以)?"
    r"(?:证明|证实|确认|表明)(?:了)?(?:两个|两种|两者|各)?(?:变量|参数|风险|故障)?(?:统计|相互)?独立",
    re.I,
)


def independence(a):
    for page, raw in a.doc.pages.items():
        if page >= min(a.facts.get("ai", {}).get("pages", []), default=len(a.doc.pages) + 1):
            break
        text = compact(raw)
        for m in HEATMAP.finditer(text):
            context = text[max(0, m.start() - 70) : m.end() + 130]
            if (
                NEGATE.search(context.replace(m[0], ""))
                or QUALIFIED.search(context)
                or re.match(r"\s*[?？]", text[m.end() :])
                or re.search(
                    r"(?:whether|incorrect|wrong|erroneous|mistaken|untrue|false|misleading|质疑|不应|误称|错误|依赖性检验|联合分布)",
                    context,
                    re.I,
                )
            ):
                continue
            a.add(
                "logic.independence",
                ASK,
                [page],
                "热图分层能否推出统计独立？",
                "若“独立”指两个随机输入统计独立，令 X = Y，且二者同为取 0、1 各半的随机变量。"
                "在试验网格上取响应 T(x,y) = x、C(x,y) = y，仍会呈现横纵分层，混合偏导也为零。"
                "但 P(X=1, Y=1) = 1/2，与边缘概率之积 1/4 不等。"
                "若作者只讨论模型输出对输入的敏感方向，图示可以支持该解释。",
                "区分响应的可分性与输入的统计独立性。说明联合抽样方式，再加入相关扰动比较方案排名。",
                supporting_sentence(text, m),
            )
