"""Optional OCR cross-check for a labelled two-factor transport sensitivity grid.

Only raise a question. A grid evaluation and an optimized table may use different
runs, allocations, conventions or seeds; even matching axis ticks cannot rule that out.
"""

import json
import math
import re
import shutil
import subprocess
import sys
import tempfile
from decimal import Decimal as D
from pathlib import Path

from evidence import ASK, compact, disjoint, extract, interval
from tables import plan_tables

NUM = r"\d{1,6}(?:\.\d{1,8})?"
TICKS = rf"({NUM}(?:\s*,\s*{NUM}){{2,8}})"
GRID = re.compile(
    rf"optimal allocation\s+x[∗*]?\s*=\s*({NUM}).{{0,90}}?rocket failure rate\s+"
    rf"p\s*fail\s*∈\s*\{{{TICKS}\}}\s+and elevator failure rate\s+"
    rf"λ\s*fail\s*∈\s*\{{{TICKS}\}}\s*failures/year",
    re.I,
)
CAPTION = re.compile(r"^[ \t]*Figure\s+(\d{1,3})\s*:\s*(?:two-parameter\s+)?heat\s*map\b", re.I | re.M)


def only(entries):
    return entries[0] if len(entries) == 1 else None


def inputs(doc):
    """Use only named parameters, units and the explicitly robust comparison."""
    page, m = doc.unique(CAPTION)
    if not page:
        return
    rates = doc.unique(rf"\bp\s*fail\s*=\s*({NUM})\s*%")
    intensity = doc.unique(rf"intensity\s*λ\s*=\s*({NUM})\s*(?:times|failures)/year")
    if not rates[0] or not intensity[0]:
        return
    p, lam = D(rates[1][1]) / 100, D(intensity[1][1])
    grids, robust = [], []
    for n, raw in doc.pages.items():
        text = compact(raw)
        grids.extend((n, row) for row in GRID.finditer(text))
        ratios = re.findall(rf"\bx\s*robust\s*[≈=]\s*({NUM})\s*%", text, re.I)
        if len(ratios) != 1 or not re.search(r"robust.{0,40}recommend", text, re.I):
            continue
        for table in plan_tables(raw):
            if (
                table.time_unit.lower() not in ("year", "years")
                or table.rows[0].score is None
                or not re.search(r"simulation", table.caption, re.I)
            ):
                continue
            best = only(table.winners("score"))
            if best and re.search(r"\bhybrid\b", best.name, re.I):
                robust.append((n, D(ratios[0]) / 100, table, best))
    if not only(grids) or not only(robust):
        return
    grid_page, grid = grids[0]
    t_page, share, table, plan = robust[0]
    x, y = [tuple(D(v.strip()) for v in field.split(",")) for field in (grid[2], grid[3])]
    if not (
        grid_page <= page <= grid_page + 1
        and t_page < grid_page
        and 0 < p < 1
        and 0 < lam
        and p in x
        and lam in y
        and 0 < share < 1
        and 0 < D(grid[1]) < 1
        and len(set(x)) == len(x)
        and len(set(y)) == len(y)
    ):
        return
    return dict(
        page=page,
        figure=m[1],
        p=p,
        lam=lam,
        x=x,
        y=y,
        grid_share=D(grid[1]),
        table_share=share,
        time=plan.time,
        row=plan.raw,
        table=table.caption,
        pages=[rates[0], intensity[0], grid_page, t_page, page],
    )


def crop_box(path, page, figure):
    """Get the text-free band above a uniquely located native figure caption."""
    xml = extract(path, "-f", str(page), "-l", str(page), "-bbox")
    dims = re.search(r'<page width="([\d.]+)" height="([\d.]+)"', xml)
    if not dims:
        return
    width, height = map(float, dims.groups())
    words = []
    for attrs, text in re.findall(r"<word\s+([^>]*)>(.*?)</word>", xml):
        coords = {key: float(v) for key, v in re.findall(r'([xy](?:Min|Max))="([-.\d]+)"', attrs)}
        if len(coords) == 4:
            words.append((text, coords))
    anchors = [
        coords["yMin"]
        for i, (text, coords) in enumerate(words[:-1])
        if text.lower() == "figure" and words[i + 1][0] == figure + ":"
    ]
    if len(anchors) != 1 or not 100 <= width <= 2500 or not 100 <= height <= 3000:
        return
    bottom = anchors[0]
    top = max((c["yMax"] for _, c in words if c["yMax"] < bottom - 3), default=0)
    if 0 < top < bottom < height and 0.11 < (bottom - top) / width < 0.85:
        return width, top, bottom


def chart_words(path, page, box, pixels, folder):
    sdk = Path("/Library/Developer/CommandLineTools/SDKs/MacOSX.sdk")
    swift = Path("/usr/bin/swift")
    render = shutil.which("pdftoppm")
    if not swift.is_file() or not sdk.is_dir() or not render:
        return []
    width, top, bottom = box
    scale = pixels / width
    y0, y1 = math.ceil(scale * top), math.floor(scale * bottom)
    target = Path(folder) / "plot"
    subprocess.run(
        [
            render,
            "-f",
            str(page),
            "-l",
            str(page),
            "-singlefile",
            "-r",
            f"{scale * 72:.6f}",
            "-x",
            "0",
            "-y",
            str(y0),
            "-W",
            str(pixels),
            "-H",
            str(y1 - y0),
            "-png",
            str(path.resolve()),
            str(target),
        ],
        capture_output=True,
        check=True,
        timeout=40,
    )
    result = subprocess.run(
        [
            str(swift),
            "-sdk",
            str(sdk),
            str(Path(__file__).with_name("chart_ocr.swift")),
            str(target.with_suffix(".png")),
        ],
        capture_output=True,
        check=True,
        timeout=50,
    )
    return json.loads(result.stdout)


def cell(words, spec):
    """Recover actual tick positions. Never assume row/column order or take a nearest value."""
    words = [w for w in words if w["confidence"] >= 0.80]

    def named(label, rotated=False):
        return [
            w
            for w in words
            if w.get("rotated", False) == rotated and re.sub(r"\s+", "", w["text"].lower()) == label
        ]

    title = only(named("expectedtime(years)"))
    if not title:
        return
    axis = only([w for w in named("rocketfailurerate") if abs(w["x"] - title["x"]) < 0.02])
    if not axis or axis["y"] - title["y"] < 0.36:
        return
    x0, y0, y1 = title["x"], title["y"], axis["y"]
    # Pair the tick series with the matching annual failure unit on its left.
    unit = only(
        [
            w
            for w in named("elevatorfailurerate(failures/year)", True)
            if 0.045 < x0 - w["x"] < 0.26 and y0 < w["y"] < y1
        ]
    )
    if not unit:
        return
    half = x0 - unit["x"]
    values = []
    for w in words:
        raw = re.sub(r"\s+", "", w["text"])
        # A short tick to the right of a vertical label sometimes becomes
        # a trailing dash. Never repair a sign, data cell or selected tick.
        if 0 < w["x"] - unit["x"] < 0.17 * half and re.fullmatch(NUM + "-", raw):
            if D(raw[:-1]) in spec["y"] and D(raw[:-1]) != spec["lam"]:
                raw = raw[:-1]
        if re.fullmatch(NUM, raw) and y0 < w["y"] < y1 and abs(w["x"] - x0) < half:
            values.append((w["x"], w["y"], D(raw)))
    xs = sorted(t for t in values if y1 - t[1] < 0.08 * (y1 - y0) and t[2] in spec["x"])
    ys = sorted(
        (t for t in values if t[0] - unit["x"] < 0.17 * half and t[2] in spec["y"]), key=lambda t: t[1]
    )
    for ticks, expected, dim in ((xs, spec["x"], 0), (ys, spec["y"], 1)):
        if len(ticks) != len(expected) or set(t[2] for t in ticks) != set(expected):
            return
        spacings = [b[dim] - a[dim] for a, b in zip(ticks, ticks[1:])]
        if min(spacings) <= 0.012 or max(spacings) > 1.18 * min(spacings):
            return
    if abs((xs[0][0] + xs[-1][0]) / 2 - x0) > 0.015:
        return
    # Require a full, rectangular, uniquely populated numeric grid.
    cells = {}
    for x, _, p in xs:
        for _, y, rate in ys:
            value = only([v for i, j, v in values if abs(x - i) < 0.009 and abs(y - j) < 0.012])
            if value is None or value <= 0:
                return
            cells[p, rate] = value
    return cells.get((spec["p"], spec["lam"]))


def inspect_grid(a, temp_root=None):
    if sys.platform != "darwin" or not a.doc.path:
        return
    spec = inputs(a.doc)
    if not spec:
        return
    box = crop_box(a.doc.path, spec["page"], spec["figure"])
    if not box:
        return
    with tempfile.TemporaryDirectory(dir=temp_root, prefix="grid-") as folder:
        readings = [
            cell(chart_words(a.doc.path, spec["page"], box, pixels, folder), spec)
            for pixels in (4080, 3672)
        ]
    if readings[0] is None or readings[0] != readings[1]:
        return
    value, duration = readings[0], spec["time"]
    if not disjoint(interval(value), interval(duration)):
        return
    table_no = spec["table"].split(":")[0]
    a.add(
        "sensitivity.baseline",
        ASK,
        spec["pages"],
        "故障率基准点与稳健方案的工期口径相同吗？",
        f"按正文基准，火箭故障概率 p = {spec['p']}，电梯故障率 λ = {spec['lam']} 次/年。"
        f"图 {spec['figure']} 的期望时间热图在该列与该行的交点，两次本机 OCR 均读为 {value} 年。"
        f"{table_no} 中综合指标 Z 最小的混合方案为 {duration} 年。"
        f"图值减表值为 {value} − {duration} = {value - duration} 年。"
        f"敏感性分析的份额为 {spec['grid_share']}，稳健建议为 {spec['table_share']}。"
        "两处情景、抽样或统计口径可能不同。OCR 读数只能作为待核线索。",
        "先回看热图的轴与交点，再固定同一分配比例、基准参数和随机种子复跑，报告工期定义、样本均值与置信区间。",
        f"Figure {spec['figure']} · Expected Time (Years) · OCR | {spec['row']}",
    )
    return spec["page"]
