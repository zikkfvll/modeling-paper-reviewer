"""Conditional checks for an explicitly identified two-route, constant-flow model.

No paper ID, page number or reported solution is used to select or compute a result.
Each rule requires its own textual premises; unsupported layouts get no copied answers.
"""

import re
from decimal import Decimal as D
from itertools import product

from evidence import ASK, CONFLICT, LIMIT, OK, SKIP, compact, disjoint, fmt, halfstep, interval

N = r"(\d+(?:\.\d+)?)"


def flow(mass, capacity, rocket_years, x):
    return max(mass * x / capacity, rocket_years * (1 - x))


def blend(elev, rocket, x):
    return elev * x + rocket * (1 - x)


def optimize(mass, capacity, years, declining, time_weight):
    """Valid for declining linear costs/emissions, a >= b, and positive weights."""
    a, b = mass / capacity, years
    if not (a >= b > 0 and declining > 0 and time_weight > 0):
        return None
    knot = b / (a + b)
    scale = time_weight / (1 - knot) ** 2
    x = (declining + scale * knot) / (declining + scale)
    return knot, x, flow(mass, capacity, b, x), declining * (1 - x) ** 2 + scale * (x - knot) ** 2


def rounded_total(display_share, display_years, mass, cap):
    xi = interval(display_share, D("0.01"))
    ti = interval(display_years)
    # A lower bound on the bottleneck doesn't need rocket launch assumptions.
    return (mass * xi[0] / cap, mass * xi[1] / cap), ti, mass * xi[0] - cap * ti[1]


def first_year(target, fraction, cap):
    return target * (1 - fraction), target * (1 - fraction) - cap, 1 - cap / target


def _support(doc, pattern):
    return [p for p, _ in doc.hits(pattern)]


def transport(a):
    doc = a.doc
    pc, cm = doc.unique(
        r"R\s*S\s*E\s*=\s*nH\s*·\s*Qelev\s*=\s*(\d{1,4})\s*×\s*([0-9][0-9, ]{0,20}?)\s*=\s*([0-9][0-9, ]{0,20}?)\s*tons/year\s*\(1\)"
    )
    if not pc or not re.search(r"per galactic harbou?r\b", compact(doc.pages[pc]), re.I):
        return
    n, q, cap = [D(re.sub(r"[, ]", "", v)) for v in cm.groups()]
    if n != 3:
        return
    a.profile = "通用文本核查 + 三港恒定运力模型（按论文结构匹配）"
    if n * q != cap or min(n, q, cap) <= 0:
        a.add(
            "capacity.product",
            CONFLICT,
            [pc],
            "总运力与乘积不符",
            f"{n} × {q} 与 {cap} 不相容。",
            "核对港数、每港运力和单位后再核后续结果。",
            cm[0],
        )
        return
    a.fact("capacity", cap, [pc], "吨/年", "式（1），每港读法来自作者")
    a.add(
        "capacity.product",
        OK,
        [pc],
        "三港年运力乘法",
        f"{n} × {q:,} = {cap:,} 吨/年。",
        "沿用文内每港口径，题面措辞未单独裁决。",
        cm[0],
    )
    fixed = _support(doc, r"Static Technological Baseline")
    if fixed:
        water(a, cap, pc, fixed[0])
    else:
        a.add(
            "water.model",
            SKIP,
            [pc],
            "未识别固定技术假设",
            "建设期运力不能直接外推至运营期。",
            "补充运营年有效能力。",
        )
    carbon(a)
    pm, mm = doc.unique(r"Mtotal\s*=\s*10(\d)\s*tons")
    power = [] if not pm else [i for prev, i in doc.powers(pm) if re.search(r"M total =$", prev)]
    if not pm or power != [int(mm[1])]:
        a.add(
            "mass.power",
            SKIP,
            [pm, pc],
            "总质量的上标无法唯一确认",
            "PDF 线性文本可能丢失指数格式。",
            "回看原式，在确认数量级前不计算工期。",
        )
        return
    mass = D(10) ** power[0]
    a.fact("mass", mass, [pm], "吨", "总质量由 PDF 字形的上标与基线交叉确认")
    pt, title = doc.unique(
        r"Table\s+\d+:\s*Task\s*1:\s*Scenario\s+Performance\s+Under\s+Ideal\s+Conditions"
    )
    pf, formula = doc.unique(r"T\s*\(x\)\s*=\s*max[^\n]*\(10\)")
    if (
        not pt
        or not pf
        or not fixed
        or not (
            "under concurrent execution" in compact(doc.pages[pf]).lower()
            and re.search(r"x\s*·\s*Mtotal", doc.pages[pf])
            and "RCR" in doc.pages[pf]
        )
    ):
        a.add(
            "ideal.model",
            SKIP,
            [pc, pt, pf],
            "并行工期的前提未能唯一定位",
            "缺同一理想情景的表格、式（10）或连续并行假设。",
            "不套用别篇的恒流模型。",
        )
        return
    table = compact(doc.pages[pt][title.end() :])
    head = re.search(r"Metric\s+Pure\s+SE\s+Pure\s+Rocket\s+Hybrid", table, re.I)
    labs = re.search(r"SE Allocation \(%\) 100% 0% " + N + r"%", table)
    costs = re.search(r"Total Cost \(Trillion USD\) " + N + " " + N + " " + N, table)
    times = re.search(r"Construction Time \(Years\) " + N + " " + N + " " + N, table)
    if not (head and labs and times) or not D(0) <= D(labs[1]) <= D(100) or D(times[2]) <= 0:
        a.add(
            "ideal.table",
            SKIP,
            [pt],
            "理想方案的列顺序或数字无法确认",
            "缺带单位的工期行或份额行。",
            "先核表头及合并单元格。",
        )
        return
    x, b = D(labs[1]) / 100, D(times[2])
    a.fact("ideal_share", labs[1], [pt], "%", "理想表的电梯份额")
    a.fact("rocket_only", times[2], [pt], "年", "采用表中纯火箭端点，不声称已复现站点运力")
    t = flow(mass, cap, b, x)
    lo, ti, gap = rounded_total(labs[1], times[3], mass, cap)
    bmin, bmax = interval(times[2])
    xlo, xhi = interval(labs[1], D(".01"))
    possible = (max(lo[0], bmin * (1 - xhi)), max(lo[1], bmax * (1 - xlo)))
    bad = disjoint(possible, ti)
    a.fact("duration", t, [pm, pc, pf, pt], "年", "式（10）代回显示份额，未舍入")
    a.add(
        "ideal.duration",
        CONFLICT if bad else OK,
        [pm, pc, pf, pt],
        "理想份额与工期无法同时成立" if bad else "工期与显示精度相容",
        f"式（10）取两路工期最大值。{x} × {mass:,} ÷ {cap:,} = {fmt(x * mass / cap)} 年，"
        f"另一路 (1 − {x}) × {b} = {fmt((1 - x) * b)} 年。总工期 {fmt(t)} 年，原表 {times[3]} 年，差 {fmt(t - D(times[3]))} 年。"
        f"考虑显示精度，代回包络为 {fmt(possible[0], 5)} 至 {fmt(possible[1], 5)} 年，表内为 {ti[0]} 至 {ti[1]} 年。"
        + (f"最有利时电梯仍差 {fmt(gap, 1)} 吨。" if gap > 0 else ""),
        "核对理想与稳健两次输出的情景标记。" if bad else "舍入相容不等于证明模型正确。",
        labs[0] + " | " + times[0],
    )
    adjust, contrast = doc.unique(r"xideal\s*≈\s*" + N + r"%\s*to\s*xrobust\s*≈\s*" + N + r"%")
    if adjust and 0 <= D(contrast[1]) <= 100:
        y = D(contrast[1]) / 100
        t2 = flow(mass, cap, b, y)
        ylo, yhi = interval(contrast[1], D(".01"))
        tr = (max(mass * ylo / cap, bmin * (1 - yhi)), max(mass * yhi / cap, bmax * (1 - ylo)))
        a.add(
            "ideal.alternative",
            ASK if disjoint(tr, ti) else OK,
            [pt, adjust, pf, pc],
            "区分调整前、后的份额",
            f"调整前 {contrast[1]}% 对应 {fmt(t2, 6)} 年，对照表中 {times[3]} 年。调整后 {contrast[2]}% 属另一情景。",
            "核对未舍入结果，不能仅凭吻合认定误植原因。",
            contrast[0],
        )
    if costs and re.search(r"C\(x\)\s*=[^\n]*\(11\)", doc.pages[pf]):
        cost_check(a, costs, pt, pf, pc, mass, cap, b, x, xlo, xhi)
    else:
        a.add(
            "ideal.cost",
            SKIP,
            [pf, pt],
            "无法唯一识别线性费用式或端点",
            "保留工期检查。",
            "请人工核查单价、货币和成本函数。",
        )


def cost_check(a, costs, pt, pf, pc, mass, cap, b, x, xlo, xhi):
    ce, cr, ch = map(D, costs.groups())
    c = blend(ce, cr, x)
    bounds = [blend(*args) for args in product(interval(costs[1]), interval(costs[2]), (xlo, xhi))]
    bad = disjoint((min(bounds), max(bounds)), interval(costs[3]))
    a.fact("cost", c, [pf, pt], "万亿美元", "按式（11）线性插值")
    a.add(
        "ideal.cost",
        CONFLICT if bad else OK,
        [pf, pt],
        "混合成本与两端单价不相容" if bad else "线性成本相容",
        f"式（11）给出 {ce} × {x} + {cr} × {1 - x} = {c} 万亿美元。相对原表 {ch}，差 {c - ch} 万亿美元。"
        f"允许两端成本及份额同时舍入，范围为 {fmt(min(bounds), 5)} 至 {fmt(max(bounds), 5)} 万亿美元。",
        "核实是否引入式（11）没写的固定费，重算对应节省率。",
        costs[0],
    )
    units = re.search(r"lowest unit cost\s*\(\$([\d,.]+)/ton\)", a.doc.pages[pt], re.I)
    if units:
        usd = ce * D(10) ** 12 / mass
        raw = units[1].replace(",", "")
        bad = disjoint(interval(costs[1], D(10) ** 12 / mass), interval(raw))
        a.add(
            "ideal.unit",
            CONFLICT if bad else OK,
            [pt, pc],
            "纯电梯单价量纲" if not bad else "纯电梯单价与总成本不符",
            f"{ce} × 10^12 美元 ÷ {mass:,} 吨 = {fmt(usd, 2)} 美元/吨，正文给出 {raw} 美元/吨。",
            "检查美元/千克与美元/吨的标注，不能凭结果反推真实计费口径。",
            units[0],
        )
    pw, weights = a.doc.unique(r"Task 1:\s*wc\s*=\s*" + N + r",\s*wt\s*=\s*" + N)
    norm = [n for n in _support(a.doc, r"Quadratic Weighted Normalization") if "(15)" in a.doc.pages[n]]
    if not pw or len(norm) != 1 or cr <= ce or not re.search(r"\(15\)", a.doc.pages[norm[0]]):
        return
    wc, wt = map(D, weights.groups())
    opt = optimize(mass, cap, b, wc, wt)
    if not opt:
        return
    knot, y, t, z = opt
    a.fact("x_fast", knot * 100, [pt, pf, pc], "％", "同时完工点")
    a.fact("x_ideal", y * 100, [pt, pf, pc, pw, norm[0]], "％", "按印刷权重和纯火箭端点复算的连续解")
    pfig = _support(a.doc, r"Figure\s+\d+:\s*Cost-Time Pareto Frontier")
    if pfig:
        a.add(
            "pareto",
            ASK,
            [pf, pt, pc] + pfig,
            "复查帕累托前沿的标注",
            f"取电梯份额 {fmt(knot * 100, 4)}%，费时 {fmt(mass * knot / cap)} 年、费用 {fmt(blend(ce, cr, knot))} 万亿美元，均低于纯火箭的 {b} 年和 {cr} 万亿美元。",
            "核对图中是否把同时更慢、更贵的分支也标成有效前沿。",
        )
    ztab = re.search(r"Pain Index Z\s*\(x\)\s+" + N + r"\s+" + N + r"\s+" + N, a.doc.pages[pt])
    if ztab:
        a.add(
            "ideal.objective",
            ASK if abs(z - D(ztab[3])) > halfstep(ztab[3]) else OK,
            [pt, pf, pc, pw, norm[0]],
            "按论文归一化规则复算最优点",
            f"记同步完工份额为 k。右支目标为 {wc}(1−x)² + {wt}[(x−k)/(1−k)]²。"
            f"最小值 {fmt(z, 6)}，原表为 {ztab[3]}。份额 {fmt(100 * y, 5)}%，工期 {fmt(t)} 年，成本 {fmt(blend(ce, cr, y))} 万亿美元。",
            "按印刷端点和固定权重复算。请提供实际归一化边界和未舍入输入。",
            ztab[0],
        )


def water(a, cap, pc, fix):
    doc = a.doc
    ps, st = doc.unique(
        r"remaining\s+(?:portion|part)\s+of\s+(?:the\s+)?water\s+(?:target|demand)\s+"
        r"(?:is|will be)\s+delivered\s+continuously\s+(?:over|during)\s+(?:the\s+)?operational\s+year\b"
    )
    pw, wt = doc.unique(
        r"Wtarget\s*=\s*" + N + r"\s*×\s*Wrigid\s*=\s*" + N + r"\s*\(10(\d)\s*tons\)\.?\s*\(31\)"
    )
    pr, rt = doc.unique(r"r[∗*]\s*=\s*" + N + r"%\s*\(32\)")
    if not (ps and pw and pr):
        a.add(
            "water.inputs",
            SKIP,
            [pc, ps, pw, pr],
            "未识别运营年供水的全部条件",
            "缺交付方式、供水目标或前置比例。",
            "确认运输与供水是否共用运力。",
        )
        return
    known = any(
        exp == int(wt[3]) and prev.endswith("= " + wt[2]) and "target" in prev
        for prev, exp in doc.powers(pw)
    )
    path = compact(doc.pages[ps][st.start() : st.end() + 290])
    if (
        not known
        or not re.search(r"via the Space Elevator System\.", path)
        or not re.search(r"\(1\s*[−-]\s*r\)\s*·\s*Wtarget", path)
        or not re.search(r"\(29\)", path)
        or not 0 <= D(rt[1]) <= 100
        or not D(wt[2]) > 0
    ):
        a.add(
            "water.premise",
            SKIP,
            [ps, pw, pr],
            "供水单位、式（29）或运输方式未能确认",
            "未将模糊的 10 的幂直接转为吨。",
            "核对原式和运营期运力。",
        )
        return
    excerpt = wt[0].replace("(10" + wt[3] + " tons)", "(10^" + wt[3] + " tons)")
    factor = D(10) ** int(wt[3])
    w, r = D(wt[2]) * factor, D(rt[1]) / 100
    need, gap, rmin = first_year(w, r, cap)
    lower = interval(wt[2], factor)[0] * (1 - interval(rt[1], D(".01"))[1]) - cap
    a.fact("water_target", w, [pw], "吨", "式（31）的吨数经上标检查")
    a.fact("initial", rt[1], [pr], "%", "式（32）的初始比例")
    a.fact("water_gap", gap, [pc, pw, pr, ps], "吨", "仅按原三港、全年满负荷且无其他占用")
    a.fact("initial_bound", rmin * 100, [pc, pw], "％", "年总量必要条件，不代表逐日可靠")
    a.add(
        "water.capacity",
        LIMIT if lower > 0 else (ASK if gap > 0 else OK),
        [fix, pc, ps, pw, pr],
        "原三港全年满运仍无法完成补水目标" if lower > 0 else "补水全年运力核查",
        f"按式（29）（31）（32），若维持原三港且当年余量全部走电梯，{w:,} × (1 − {r}) = {fmt(need, 2)} 吨。"
        f"减去年运力 {cap:,} 吨，差 {fmt(gap, 2)} 吨。前置比例至少为 max(0, 1 − {cap:,}/{w:,}) = {fmt(100 * max(D(0), rmin), 5)}%。"
        + (f"同时向有利方向舍入后，缺口仍超过 {int(lower):,} 吨。" if lower > 0 else ""),
        "先补入运营期增容或其他通道日历。年总量通过后还要检验逐日库存，不能将此下界当作安全比例。",
        excerpt + " | " + rt[0],
    )
    rigid = re.search(r"Wrigid\s*=\s*" + N + r"\s*\(10" + wt[3] + r"\s*tons", doc.pages[pw])
    if rigid:
        # Redundancy is an explicit policy coefficient, not a measured quantity.
        val = D(rigid[1]) * D(wt[1])
        good = not disjoint(interval(rigid[1], D(wt[1])), interval(wt[2]))
        a.add(
            "water.rounding",
            OK if good else ASK,
            [pw],
            "供水安全余量的舍入",
            f"式（31）中 {rigid[1]} × {wt[1]} = {val}，显示值为 {wt[2]}，单位均为 10^{wt[3]} 吨。",
            "缓冲目标的乘法与执行所需的运力是两项检验。",
            excerpt,
        )


def carbon(a):
    doc = a.doc
    pg, g = doc.unique(r"grid intensity \(" + N + r"\s*kg CO2\s*/kWh\)")
    pe, e = doc.unique(r"energy consumption EGEO\s*=\s*" + N + r"\s*kWh/kg")
    pf, f = doc.unique(r"εSE\s*=\s*EGEO\s*×\s*" + N + r"\s*≈\s*" + N + r"\s*g CO2\s*e/kg\s*\(34\)")
    if pg and pe and pf and D(g[1]) == D(f[1]):
        val = D(g[1]) * D(e[1]) * 1000
        iv = [x * y * 1000 for x, y in product(interval(g[1]), interval(e[1]))]
        mismatch = disjoint((min(iv), max(iv)), interval(f[2]))
        a.fact("electricity", val, [pg, pe, pf], "克二氧化碳/千克", "仅电力项，文内参数的单位换算")
        a.add(
            "carbon.power",
            CONFLICT if mismatch else OK,
            [pg, pe, pf],
            "电力排放强度的单位换算" + ("不相容" if mismatch else "相容"),
            f"{e[1]} 千瓦时/千克 × {g[1]} 千克二氧化碳/千瓦时 × 1,000 = {fmt(val, 3)} 克二氧化碳/千克。"
            f"式（34）写 {f[2]}，差 {fmt(val - D(f[2]), 3)}。即使按输入末位舍入，范围也为 {fmt(min(iv), 3)} 至 {fmt(max(iv), 3)}。",
            "回查耗电、电网和货载口径。这个电力分项不足以单独估算全生命周期排放。",
            f[0],
        )
    else:
        a.add(
            "carbon.missing",
            SKIP,
            [pg, pe, pf],
            "电力排放证据不足",
            "电网、耗电量及结果的单位未能同时确认。",
            "保留原文待核。",
        )
    if a.question is None:
        return
    pq, m = a.question.unique(r"(\d+)\s*[-–]\s*(\d+)\s*metric\s+tons\s+of\s+payload\s+to\s+the\s+Moon")
    pa, h = doc.unique(
        r"([0-9][\d,]{0,20})\s+tons CO2\s+εCR\s*=\s*≈\s*" + N + r"\s*g CO2\s*e/kg\s*\(33\)"
    )
    if not (pq and pa and re.search("Plaunch", doc.pages[pa])):
        return
    amin, amax = D(m[1]), D(m[2])
    if not 0 < amin <= amax:
        return
    co2 = D(h[1].replace(",", ""))
    low, high = co2 * 1000 / amax, co2 * 1000 / amin
    a.add(
        "carbon.payload",
        LIMIT if disjoint((low, high), interval(h[2])) else OK,
        [pa],
        "按题面载荷复查火箭直接排放",
        f"题面第 {pq} 页每发 {amin} 至 {amax} 吨。若式（33）分母取此净载荷，按每发 {co2:,} 吨二氧化碳，强度为 {fmt(low, 2)} 至 {fmt(high, 2)} 克/千克。原式写 {h[2]} 克/千克。",
        "确认分母指月面净交付量还是其他载荷，另列锚点转运。",
        f"式（33）  {h[1]} tons CO2 / Plaunch ≈ {h[2]} g CO2 e/kg",
    )
