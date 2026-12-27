"""Evidence-based reading prompts, never an official score or prediction."""

import re

from evidence import ASK, CONFLICT, LIMIT, compact


def select(a, pattern, preference="first"):
    pattern = re.compile(pattern, re.I)
    found = []
    for n, raw in a.doc.pages.items():
        if not raw.strip() or n in a.facts.get("ai", {}).get("pages", []):
            continue
        lines = [line for line in raw.splitlines() if not re.search(r"\.\s+\.\s+\.", line)]
        t = compact(re.sub(r"(?<=[a-z])-\s*\n\s*(?=[a-z])", "-", "\n".join(lines)))
        m = pattern.search(t)
        if m:
            left = max(t.rfind(". ", 0, m.start()) + 2, t.rfind("。", 0, m.start()) + 1, 0)
            if left == 1 or m.start() - left > 85:
                left = max(t.rfind(" ", 0, max(0, m.start() - 40)) + 1, 0)
            right = re.search(r"[。！？]|(?<![0-9])[.!?](?= |$)", t[m.end() : m.end() + 120])
            section = t[left : m.end() + (right.end() if right else 85)]
            if not right and len(t) > m.end() + 85:
                section = section.rsplit(" ", 1)[0] + "…"
            found.append((n, section))
    if not found:
        return [], ""
    i = -1 if preference == "last" else 0
    return [found[i][0]], found[i][1]


def judge(a):
    """Give a local reading guide with distinct direct and interpretive evidence."""
    result = []

    def add(dim, pages, claim, question, quote=""):
        result.append(
            {
                "dimension": dim,
                "pages": sorted(set(pages)),
                "comment": claim,
                "question": question,
                "source": quote,
            }
        )

    def trouble(key):
        return next((f for f in a.by(key) if f.status in (ASK, CONFLICT, LIMIT)), None)

    scarce = [r for r in a.index if r["chars"] < 24]
    if len(scarce) == len(a.index):
        add(
            "文本覆盖",
            [r["page"] for r in scarce],
            "当前没有足够文本支撑判断。",
            "请对照可检索的 PDF 或检查原图。",
        )
        return result
    water = trouble("water.capacity")
    if water:
        add(
            "建模",
            water.pages,
            "库存递推明确了预存与补运的时间差。年补运量超出原有上限，模拟中的到货过程需要先通过运力检查。",
            "把每日到货截在实际能力内后，首次触发预警的是哪一天？哪个渠道能赶在这一天之前补足缺口？",
        )
    else:
        ps, q = select(
            a,
            r"\b(?:subject to|capacity constraint|assumption\s*[1-9]|constraint[s]? (?:is|are))\b|约束条件|假设[一二三四1-9]|满足约束",
        )
        add(
            "建模",
            ps,
            "可从摘录所示的假设或限制入手，逐项核对输出是否可执行。"
            if ps
            else "未自动定位明确的约束句。数学排版或图片可能遗漏。",
            "能否给出一个只用题面上限就能手算的可行性检验？若加入损耗，推荐还成立吗？",
            q,
        )
    pareto = trouble("pareto")
    if pareto:
        add(
            "创新",
            pareto.pages,
            "两通道的同时完工点提供了可比较的简单方案。把偏好写入目标函数的价值，应体现在它相对这个方案改变了什么。",
            "相对同步完工点，推荐方案多花多少时间、节省多少费用？不同客户会在哪个权重下换方案？",
        )
    else:
        ps, q = select(
            a,
            r"\b(?:ablation|benchmark|baseline|compared (?:with|to)|outperform|novel)\b|对照实验|基准模型|消融|创新点|相较于",
        )
        add(
            "创新",
            ps,
            "发现对照或创新相关表述，尚需检验是否在相同条件下比较。"
            if ps
            else "未自动提取到对照证据，暂缓评价独创性。",
            "去掉作者新增的模块，保持输入与预算相同，哪些决策或误差会改变？",
            q,
        )
    ps, q = select(
        a,
        r"confirms independence|proves? (?:that |the )?(?:independence|causality)|证明.{0,6}(?:独立性|因果)",
    )
    if ps:
        add(
            "论证",
            ps,
            "文中出现关于独立性或因果的强断言。输出的形状和输入随机变量的联合分布属于不同层面的证据。",
            "换成相关扰动或共同冲击，原结论还成立吗？哪些观测能区分两种机制？",
            q,
        )
    else:
        ps, q = select(
            a,
            r"confidence interval|sensitivity analysis|cross.validation|out.of.sample|[0-9,]+ (?:iterations|simulations)|敏感性分析|检验集|交叉验证|置信区间|样本外",
            "last",
        )
        add(
            "论证",
            ps,
            "发现验证或不确定性分析线索。需区别拟合数据、调参数据和最终检验数据。"
            if ps
            else "没有定位到可独立验证的实验说明，不能据此认定论文没有验证。",
            "哪条未用于选模型的观察或边界情况最可能推翻结论？评价指标对应哪个样本和分母？",
            q,
        )
    letter = trouble("letter.pages")
    mismatch = trouble("claim.repeated") or trouble("ideal.duration")
    if letter or mismatch:
        add(
            "表达",
            [p for f in (letter, mismatch) if f for p in f.pages],
            ("信件超过题面指定的单页范围。" if letter else "")
            + ("同一方案的关键值需要回到原表逐项复查。" if mismatch else ""),
            "只读摘要或信件，能否还原同一情景的选择、代价以及改选条件？",
        )
    else:
        ps, q = select(
            a,
            r"recommend(?:ation|ed|s)?\b|our results (?:show|indicate)|结论表明|研究发现|建议采取|我们建议",
            "last",
        )
        add(
            "表达",
            ps,
            "定位到建议或结果句，值得检查其条件是否跟结论一起出现。"
            if ps
            else "未定位到稳定的结论句，建议检查图表、摘要与单独信件。",
            "把最后的建议缩成一句话，能否清楚写出对象、行动、单位、条件与风险？",
            q,
        )
    return result
