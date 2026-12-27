"""Read a conservative subset of cost/time tables directly from the native PDF text."""

import re
from dataclasses import dataclass
from decimal import Decimal as D
from typing import Optional

from evidence import NUMBER, compact

HEADER = re.compile(
    r"(?:plan|option|scenario|方案|情景)\s+(?:total\s+)?(?:cost|费用|成本|总成本|总费用)"
    r"\s*[(（](USD|CNY|元|万元)[)）]\s+"
    r"(?:time|duration|工期|用时)\s*[(（](days?|天|h|小时|years?|年)[)）]"
    r"(?:\s+((?:composite\s+index|综合指数)\s*Z))?",
    re.I,
)
ROW = re.compile(
    rf"([\w][\w +&()（）/-]{{0,53}}?)\s{{2,}}({NUMBER})"
    rf"(?:\s+(thousand|million|billion|trillion))?\s+({NUMBER})(?:\s+({NUMBER}))?",
    re.I,
)
CAPTION = re.compile(r"(?:table|表)\s*\d+\s*[:.：、 ]\s*.{1,135}", re.I)
EXCLUDE = {"total", "合计", "总计", "平均", "mean", "average", "median", "中位数"}


@dataclass(frozen=True)
class Plan:
    name: str
    cost: D
    time: D
    score: Optional[D]
    raw: str


@dataclass(frozen=True)
class Table:
    caption: str
    header: str
    cost_unit: str
    time_unit: str
    rows: tuple

    def winners(self, key):
        best = min(getattr(row, key) for row in self.rows)
        return [row for row in self.rows if getattr(row, key) == best]

    def summary(self):
        def lowest(key, unit):
            chosen = self.winners(key)
            return "、".join(r.name for r in chosen) + f"（{getattr(chosen[0], key)} {unit}）"

        summary = (
            f"按印刷值，费用最低为 {lowest('cost', self.cost_unit)}，"
            f"工期最短为 {lowest('time', self.time_unit)}。"
        )
        if self.rows[0].score is not None:
            best = self.winners("score")
            names = "、".join(r.name for r in best)
            summary += f"综合指标 Z 最小为 {names}（{best[0].score}）。"
        if len(self.rows) <= 6:
            summary += (
                "各方案的费用与工期依次为 "
                + "，".join(
                    f"{row.name}（{row.cost} {self.cost_unit}，{row.time} {self.time_unit}）"
                    for row in self.rows
                )
                + "。"
            )
        return summary


def plan_tables(text):
    """Never mix pages, collapse units, fill missing cells or rank just a table prefix."""
    lines = [line.strip().expandtabs(4) for line in text.splitlines() if line.strip()]
    for i, header in enumerate(lines):
        m = HEADER.fullmatch(header)
        if not m:
            continue
        caption = lines[i - 1] if i and CAPTION.fullmatch(lines[i - 1]) else ""
        cost, time, score = m.groups()
        rows, names, scales = [], set(), set()
        for raw in lines[i + 1 :]:
            if HEADER.fullmatch(raw) or CAPTION.fullmatch(raw):
                break
            entry = ROW.fullmatch(raw) if len(raw) <= 200 else None
            if not entry:
                # A malformed, wrapped or partly empty row invalidates the ranking.
                if re.search(r"\S\s{2,}\S", raw) and re.search(r"\d|N/A|—", raw, re.I):
                    rows.clear()
                break
            name = compact(entry[1])
            key = name.casefold()
            scale = (entry[3] or "").title()
            # Extra columns, mixed scales, totals and duplicates are ambiguous.
            if (
                len(rows) >= 32
                or key in names
                or key in EXCLUDE
                or re.search(r"\s{2,}\d", entry[1])
                or bool(score) != bool(entry[5])
                or (scale and cost.upper() not in ("USD", "CNY"))
            ):
                rows.clear()
                break
            names.add(key)
            scales.add(scale)
            c, t, z = (D(v.replace(",", "")) if v else None for v in (entry[2], entry[4], entry[5]))
            rows.append(Plan(name, c, t, z, raw))
        if len(rows) >= 2 and len(scales) == 1:
            yield Table(caption, header, (scales.pop() + " " + cost).strip(), time, tuple(rows))
