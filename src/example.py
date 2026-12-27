"""Original teaching exercise. Generates small deterministic PDFs with no dependencies."""

import textwrap


def _pdf(streams):
    # Built-in PostScript fonts keep the exercise portable.
    objects = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        "",
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold >>",
        "<< /Type /Font /Subtype /Type1 /BaseFont /Courier >>",
    ]
    kids = []
    for stream in streams:
        p = len(objects) + 1
        kids.append(f"{p} 0 R")
        objects.extend(
            [
                f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents {p + 1} 0 R "
                "/Resources << /Font << /R 3 0 R /B 4 0 R /M 5 0 R >> >> >>",
                f"<< /Length {len(stream)} >>\nstream\n{stream}\nendstream",
            ]
        )
    objects[1] = f"<< /Type /Pages /Count {len(kids)} /Kids [{' '.join(kids)}] >>"
    data = bytearray(b"%PDF-1.4\n%\xc2\xb5\xc2\xb5\n")
    offsets = []
    for i, obj in enumerate(objects, 1):
        offsets.append(len(data))
        data += f"{i} 0 obj\n{obj}\nendobj\n".encode("ascii")
    xref = len(data)
    data += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    for n in offsets:
        data += f"{n:010} 00000 n \n".encode()
    data += (f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n").encode()
    return bytes(data)


INK, SEA, HINT = "0.10 0.20 0.30", "0.00 0.42 0.38", "0.32 0.40 0.49"


def text(x, y, value, size=12, face="R", color=INK):
    value = value.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    return f"{color} rg BT /{face} {size} Tf {x} {y} Td ({value}) Tj ET\n"


def page(n, title, subtitle, sections, kind="WORKING PAPER"):
    out = [
        text(50, 784, kind + "    /    ISLAND LOGISTICS", 10, "B", SEA),
        text(480, 784, f"PAGE   {n:02}", 10, "B", HINT),
        "0.78 0.84 0.86 RG 50 770 m 545 770 l S\n",
        text(50, 721, title, 25, "B"),
        text(50, 697, subtitle, 12, "R", HINT),
    ]
    y = 647
    for heading, lines in sections:
        out.append(text(50, y, heading, 15, "B", SEA))
        y -= 27
        for line in lines:
            mono = line.startswith("|")
            for s in [line[1:]] if mono else textwrap.wrap(line, 81, break_on_hyphens=False):
                out.append(text(50, y, s, 11 if mono else 12, "M" if mono else "R"))
                y -= 19
            y -= 9
        y -= 20
    out.append(text(50, 43, "Fictional exercise   /   All quantities are illustrative.", 10, "R", HINT))
    return "".join(out)


def chart():
    out = ["0.82 0.87 0.88 RG 68 175 m 518 175 l S\n"]
    for i, n in enumerate([360, 720, 1080, 1440]):
        x, h = 92 + 110 * i, n / 10
        out.append(f"0.07 0.49 0.46 rg {x} 175 62 {h} re f\n")
        out.append(text(x + 15, h + 185, f"{n:,}", 11, "B"))
        out.append(text(x + 13, 155, f"Day {i + 1}", 11))
    out.append("0.75 0.28 0.18 RG [4 3] 0 d 67 355 m 518 355 l S [] 0 d\n")
    out.append(text(72, 363, "Target: 1,800 kits", 11, "B", "0.65 0.22 0.16"))
    out.append(
        text(69, 117, "Figure 1: Cumulative deliveries under the recommended plan (kits).", 11, "B")
    )
    return "".join(out)


def exercise():
    problem = page(
        1,
        "Supplying an island clinic",
        "Planning exercise for a coastal transport office",
        [
            (
                "Operating conditions",
                [
                    "The clinic must receive 1,800 sealed supply kits. It has no initial stock. A ferry fleet "
                    "can deliver at most 360 kits per day in total. No other route is available.",
                    "The preferred deadline is four full sailing days. A late finish is allowed if the shortfall "
                    "is quantified and the office is told when the order will be complete.",
                ],
            ),
            (
                "Your tasks",
                [
                    "1. Determine the earliest feasible finish and the number of kits still missing at the deadline.",
                    "2. Compare the plans on cost and duration. Test the decision under one lost sailing day.",
                    "3. Recommend a plan to the clinic and explain what evidence supports its reliability.",
                ],
            ),
            ("Deliverables", ["Give a brief recommendation and show your calculations."]),
        ],
        "PROBLEM",
    )
    paper = [
        page(
            1,
            "A four-day ferry schedule",
            "Fleet allocation for a remote island clinic",
            [
                (
                    "Summary",
                    [
                        "We recommend plan Bay. All 1,800 kits will reach the clinic by the end of day four. "
                        "The fleet is the only source of supplies. We assume every sailing is available.",
                        "Our optimized loading rule reduces trips compared with the baseline. We therefore "
                        "recommend this timetable even during a storm.",
                    ],
                ),
                (
                    "1   Scope and assumptions",
                    [
                        "The clinic starts with zero inventory. Each kit is indivisible. We treat loading and "
                        "unloading as instantaneous. All three vessels make exactly one trip per day.",
                        "Each vessel carries at most 120 kits. The optimization minimizes the total fee, "
                        "subject to a fixed fleet capacity and the clinic's deadline.",
                    ],
                ),
                (
                    "2   Baseline",
                    [
                        "The baseline uses a fixed sailing order. The proposed rule sorts vessels by cost. "
                        "Both methods use the same three vessels. We report a reduction in cost.",
                        "Costs fell from 800.00 to 600.00, a decrease of 30%.",
                    ],
                ),
            ],
        ),
        page(
            2,
            "Capacity and deliveries",
            "Daily upper bound in the baseline weather scenario",
            [
                (
                    "3   Model inputs",
                    [
                        "|Delivery target: 1,800 kits",
                        "|Daily capacity: 360 kits/day",
                        "|Planned duration: 4 days",
                        "|120.0 * 3.0 = 360.0",
                    ],
                ),
                (
                    "4   Result",
                    [
                        "Daily departures are constant. We conclude that no delivery deficit remains at the "
                        "deadline, as shown in Figure 1."
                    ],
                ),
            ],
        )
        + chart(),
        page(
            3,
            "Comparing alternatives",
            "Cost and elapsed time are both minimized",
            [
                (
                    "5   Alternative routes",
                    [
                        "Table 1: Operating plans before weather disruptions.",
                        "|Plan             Cost (USD)          Duration (days)",
                        "|Bay                  600                    4",
                        "|Cove                 550                    4",
                        "|Cape                 510                    6",
                        "All plans use the same fleet. The route names refer to the loading order. "
                        "We report Bay as the unique least-cost option at the four-day deadline.",
                    ],
                ),
                (
                    "6   Validation",
                    [
                        "We selected the penalty parameter by minimizing error on the test set. We used the "
                        "same test set to report an unbiased final forecast error.",
                        "Across 40 trials, 32 of 40 crossings (80%) were on time. All calibration records "
                        "are from calm days.",
                    ],
                ),
                (
                    "7   Recommendation",
                    [
                        "The clinic should adopt Bay. We expect the deadline to hold even if one full sailing "
                        "day is lost. Our tests establish reliability in all weather."
                    ],
                ),
            ],
        ),
    ]
    return _pdf(paper), _pdf([problem])


if __name__ == "__main__":
    import sys
    from pathlib import Path

    out = Path(sys.argv[1])
    out.mkdir(parents=True, exist_ok=True)
    for file, payload in zip(["paper.pdf", "problem.pdf"], exercise()):
        (out / file).write_bytes(payload)
