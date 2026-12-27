"""Small feasibility certificates. Do not infer unnamed units, objectives or time bases."""

import re

from evidence import ASK, LIMIT, NUMBER, OK, compact, interval
from tables import plan_tables

COUNT = r"(?:kits?|units?|orders?|boxes|trips?|件|箱|套|次|单)"
DEM = re.compile(
    rf"(?:delivery target|total demand|交付目标|总需求(?:量)?)\s*[:：=]\s*({NUMBER})\s*({COUNT})[。.]?",
    re.I,
)
CAP = re.compile(
    rf"(?:daily capacity|daily limit|日运力(?:上限)?|每日上限|日产能)\s*[:：=]\s*({NUMBER})\s*({COUNT})\s*(?:/|per\s+)(?:day|天|日)[。.]?",
    re.I,
)
DUR = re.compile(
    rf"(?:planned duration|deadline|计划工期|交付期限)\s*[:：=]\s*({NUMBER})\s*(?:days?|天|日)[。.]?",
    re.I,
)
UNITS = {"kits": "kit", "units": "unit", "orders": "order", "boxes": "box", "trips": "trip"}


def capacity(a, p, lines):
    # Restrict the calculation to one compact, unambiguous block.
    entries = [
        [(i, m) for i, line in enumerate(lines) if (m := rx.fullmatch(line))] for rx in (DEM, CAP, DUR)
    ]
    if not all(len(matches) == 1 for matches in entries):
        return
    (i, demand), (j, cap), (k, horizon) = [matches[0] for matches in entries]
    if max(i, j, k) - min(i, j, k) != 2:
        return
    units = [m[2].lower() for m in (demand, cap)]
    if len({UNITS.get(x, x) for x in units}) != 1:
        return
    values = [m[1].replace(",", "") for m in (demand, cap, horizon)]
    if not all(s.isdigit() for s in values):
        return
    need, rate, days = map(int, values)
    certify(a, p, need, rate, days, units[0], " | ".join(m[0] for m in (demand, cap, horizon)))


def certify(a, p, need, rate, days, unit, source):
    if min(need, rate, days) <= 0:
        return
    required = (need + rate - 1) // rate
    missing = need - rate * days
    note = f"差 {missing:,} {unit}" if missing > 0 else f"余量 {abs(missing):,} {unit}"
    a.add(
        "capacity.deadline",
        LIMIT if missing > 0 else OK,
        [p],
        "按每日上限，计划期限内无法交足" if missing > 0 else "总运力覆盖需求量",
        f"若无期初存量和其他渠道，按整日与整数件计，{rate:,} × {days} = {rate * days:,} {unit}，"
        f"目标 {need:,} {unit}，{note}。最短工期下界为 ⌈{need:,} ÷ {rate:,}⌉ = {required:,} 天。"
        f"若停运一天，原期限内最多交付 {rate * (days - 1):,} {unit}。",
        f"核实库存和备用通道。若期限不变，每日总能力至少需要 {(need + days - 1) // days:,} {unit}。"
        "总量约束只给出必要条件。",
        source,
    )


def dominance(a, p, text):
    for table in plan_tables(text):
        for row in table.rows:
            # Only compare the displayed objectives. Ties can break at higher precision.
            better = [
                r
                for r in table.rows
                if r.cost <= row.cost and r.time <= row.time and (r.cost < row.cost or r.time < row.time)
            ]
            if not better:
                continue
            other = min(better, key=lambda r: (r.cost, r.time))
            uncertain = (
                interval(other.cost)[1] > interval(row.cost)[0]
                or interval(other.time)[1] > interval(row.time)[0]
            )
            a.add(
                "frontier.dominated",
                ASK if uncertain else LIMIT,
                [p],
                f"按表中费用和工期，{other.name} 优于 {row.name}",
                f"若两个目标都越小越好，且方案均可行，{other.name} 相对 {row.name} 的费用差 "
                f"{row.cost} − {other.cost} = {row.cost - other.cost} {table.cost_unit}，工期差 "
                f"{row.time} − {other.time} = {row.time - other.time} {table.time_unit}。"
                + (
                    "至少一列的舍入区间有重叠，请核对未舍入值。"
                    if uncertain
                    else "舍入区间未改变两列的优劣。"
                ),
                "核对服务水平、可靠性等其他目标，再判断是否应从有效前沿移除该方案。",
                " | ".join([table.header, other.raw, row.raw]),
            )


def bounds(a):
    for p, text in a.doc.pages.items():
        lines = [s.strip() for s in text.splitlines() if 0 < len(s.strip()) < 240]
        capacity(a, p, [compact(s) for s in lines])
        dominance(a, p, text)
        prose_capacity(a, p, text)


# A sentence offering an upper bound on completion time differs from one
# reporting a lower bound. Only the former is falsified by insufficient capacity.
WORDS = {
    w: i + 1
    for i, w in enumerate("one two three four five six seven eight nine ten eleven twelve".split())
}
WORDS.update({w: i + 1 for i, w in enumerate("一二三四五六七八九十")})
WORDS["两"] = 2
DAYS = r"(?:\d{1,6}|" + "|".join(WORDS) + ")"
EN_DEADLINE = re.compile(
    rf"\b(?:handles?|delivers?|processes?|ships?|transports?|moves?|carries|carry)\s+"
    rf"(?:at most|no more than|up to)\s+({NUMBER})\s+({COUNT})\s+(?:per|each|a)\s+day"
    rf"[,.;]?\s+(?:(?:so|hence|therefore|thus),?\s+)?({NUMBER})\s+\2\s+"
    rf"(?:(?:can|will)\s+be\s+(?:completed|delivered|processed|shipped|moved)\s+(?:within|in)|"
    rf"(?:take|require)\s+(?:only|at most))\s+({DAYS})\s+days?\b",
    re.I,
)
# A bound at the end of a sentence followed by an explicit delivery commitment.
EN_PROMISE = re.compile(
    rf"\b(?:sends?|ships?|delivers?|moves?|processes?|handles?)\s+({NUMBER})\s+({COUNT})\s+"
    rf"(?:daily|(?:per|each|a) day)\s+(?:at most|at maximum|at the most)[.;,]\s+"
    rf"(?:we|the (?:team|operator|depot|warehouse))\s+(?:promises?|guarantees?|commits? to)\s+"
    rf"(?:delivery|shipment|completion|processing)\s+of\s+({NUMBER})\s+\2\s+"
    rf"(?:in|within)\s+({DAYS})\s+days?\b",
    re.I,
)
ZH_DEADLINE = re.compile(
    rf"(?:每天|每日)(?:至多|最多|上限为)(?:能|可)?(?:交付|处理|运送|配送|运载|发出)?\s*"
    rf"({NUMBER})\s*({COUNT})[，,。；]\s*(?:所以|因此|故)?\s*({NUMBER})\s*\2"
    rf"(?:可|能够|可以|将|能)?(?:在|于)\s*({DAYS})\s*(?:天|日)内(?:全部|按期)?(?:交付|完成|送达|处理完)"
)


def prose_capacity(a, page, text):
    text = compact(text)
    for rx in EN_DEADLINE, EN_PROMISE, ZH_DEADLINE:
        for m in rx.finditer(text):
            before = text[max(0, m.start() - 42) : m.start()]
            after = text[m.end() : m.end() + 50]
            if re.search(
                r"\b(?:not|cannot|never|if|each|every)\b|每个|每台|每条|假如|如果|若", before, re.I
            ):
                continue
            if re.match(
                r"\s*(?:[?？]|with\b|if\b|unless\b|assuming\b|provided\b|需要|条件)", after, re.I
            ):
                continue
            rate, units, need, days = [s.replace(",", "").lower() for s in m.groups()]
            if not rate.isdigit() or not need.isdigit():
                continue
            days = int(days) if days.isdigit() else WORDS.get(days, 0)
            certify(a, page, int(need), int(rate), days, units, m[0])
