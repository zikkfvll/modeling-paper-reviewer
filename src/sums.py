"""Additional structure-aware arithmetic; never executes expressions from a PDF."""

import re
from decimal import Decimal as D

from evidence import ASK, NUMBER, OK, compact, disjoint, interval

FRACTION = re.compile(
    rf"(?P<kind>合格|通过|完成|缺失|有效|成功|失败|获胜|违约|覆盖|回收|命中|到达|受损|滞留)(?:样本|任务|记录|订单|设备|人数)?数?"
    rf"\s*(?:为|是|等于|[:：=])\s*(?P<part>{NUMBER})\s*(?:个|人|条|次|笔|台)?\s*[,，]\s*"
    r"(?:总(?:样本|任务|记录|订单|设备|人|观测|发射|调查)?(?:数|量|次数)|样本总数|样本量)"
    rf"\s*(?:为|是|等于|[:：=])\s*(?P<total>{NUMBER})\s*(?:个|人|条|次|笔|台)?\s*[,，]\s*"
    rf"(?:故|则|所以|因此|即)?(?P=kind)(?:率|占比|比例)\s*(?:为|是|约为|[:：=])?\s*(?P<pct>{NUMBER})\s*[%％]"
)
PAIR = re.compile(rf"({NUMBER})\s*(?:×|·|\*)\s*({NUMBER})")
FORM = re.compile(
    rf"(?:(?:[A-Za-z\u4e00-\u9fff][^=:≈：]{{0,40}})\s*[:：=]\s*)?"
    rf"(?P<expr>[^=≈:：]+?)\s*(?:=|≈)\s*(?P<value>{NUMBER})(?:\s*分)?[.。]?"
)


def extra_checks(a):
    for p, raw in a.doc.pages.items():
        for m in FRACTION.finditer(compact(raw)):
            x, y, z = [m[k].replace(",", "") for k in ("part", "total", "pct")]
            if not (x.isdigit() and y.isdigit() and int(y) > 0):
                continue
            calc = D(x) * 100 / D(y)
            err = disjoint((calc, calc), interval(z))
            a.add(
                "ratio.reversed",
                ASK if err else OK,
                [p],
                m["kind"] + "率" + ("与计数不符" if err else "与计数相容"),
                f"{x} ÷ {y} × 100% = {calc:.7g}%，文中给出 {z}%。",
                "确认是同一批样本，计数按整数处理。",
                m[0],
            )
        for line in raw.splitlines():
            if len(line) > 500 or "+" not in line:
                continue
            m = FORM.fullmatch(compact(line))
            if not m:
                continue
            pieces = m["expr"].split("+")
            if not (2 <= len(pieces) <= 16):
                continue
            groups = [PAIR.fullmatch(t.strip()) for t in pieces]
            if not all(groups):
                continue
            pairs = [(g[1].replace(",", ""), g[2].replace(",", "")) for g in groups]
            result = m["value"].replace(",", "")
            mid = sum(D(u) * D(v) for u, v in pairs)
            terms = [[x * y for x in interval(u) for y in interval(v)] for u, v in pairs]
            limits = (sum(min(t) for t in terms), sum(max(t) for t in terms))
            err = disjoint(limits, interval(result))
            a.add(
                "arith.product_sum",
                ASK if err else OK,
                [p],
                "多项乘积之和" + ("超出舍入范围" if err else "与舍入相容"),
                f"{len(pairs)} 个乘积相加为 {mid:.9g}，显示 {result}。输入各允许末位半单位，合计范围约为 {limits[0]:.9g} 至 {limits[1]:.9g}。",
                "核实各个乘积的权重、单位和是否有缺失项。",
                m[0],
            )
