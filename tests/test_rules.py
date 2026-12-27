"""Local tests. No network access. Overlay tests only change the in-memory text."""

import json
import random
import sys
import tempfile
import unittest
from decimal import Decimal as D
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from evidence import (
    ASK,
    CONFLICT,
    OK,
    SKIP,
    Audit,
    Paper,
    disjoint,
    elementary,
    halfstep,
    interval,
    mixed_totals,
    narrative,
    overview,
    raised_tons,
)
from judge import judge
from review import data, render_md, save
from transport import blend, first_year, flow, optimize, rounded_total, transport


def text_audit(pages, question=None):
    d = Paper("local.pdf", "abc", dict(enumerate(pages, 1)))
    q = Paper("q.pdf", "def", {1: question}) if question else None
    a = Audit(d, q)
    for fn in overview, elementary, narrative, mixed_totals, transport:
        fn(a)
    return a


class General(unittest.TestCase):
    def test_trailing_zero(self):
        self.assertEqual(halfstep("0.2030"), D(".00005"))
        self.assertEqual(halfstep("77.60"), D(".005"))
        self.assertEqual(interval("61.3", D(".01")), (D(".6125"), D(".6135")))

    def test_touching_rounding(self):
        self.assertFalse(disjoint(interval("12.3"), interval("12.4")))

    def test_math(self):
        a = text_audit(["6.00 × 7.00 = 42.0\n88.5 - 1.0 = 86.0\n13.0 / 0.0 = 0"])
        self.assertEqual([k.status for k in a.checks], [OK, ASK, ASK])

    def test_conversions_and_percents(self):
        a = text_audit(["2.50 t = 2500 kg\nTime: 10.0 h = 300 min\n1.00 / 4.00 = 25%"])
        self.assertEqual([k.status for k in a.checks], [OK, ASK, OK])

    def test_conversions_cross_dimension(self):
        a = text_audit(["Efficiency and costs can be different.\n1000 kg = 1.0 h\n1 year = 365 days"])
        self.assertFalse(a.by("units.convert"))

    def test_cross_scenario(self):
        a = text_audit(
            [
                "Ideal time: 15.4 years\nBaseline experiment description.",
                "Robust time: 21.1 years\nA different experiment is assessed.",
            ]
        )
        self.assertFalse(a.by("claim.repeated"))

    def test_diff_units(self):
        a = text_audit(
            [
                "理想工期：48.0 小时\n论文假设使用同一时间基准。",
                "理想工期：2.0 天\n论文采用统一时间单位。",
            ]
        )
        self.assertFalse(a.by("claim.repeated"))

    def test_range(self):
        a = text_audit(["Failure probability = 1.20\nSuccess probability = 80%\nGrowth: 120%"])
        self.assertEqual([i.status for i in a.by("prob.bound")], [ASK, OK])

    def test_fraction_and_change(self):
        a = text_audit(
            [
                "13 of 40 sites (32.5%) met the demand.\nCosts fell from 800.0 to 600.0, a decrease of 30%.\n效率由15.00增加至18.00，增幅为20%。"
            ]
        )
        self.assertEqual(a.by("ratio.percent")[0].status, OK)
        self.assertEqual([i.status for i in a.by("change.percent")], [ASK, OK])

    def test_retrieval_not_accusation(self):
        a = text_audit(
            ["The ideal fraction is 11.30% in our experiment.", "The robust threshold is 11.3% of stock."]
        )
        self.assertEqual(a.tracks[0]["pages"], [1, 2])
        self.assertFalse(any(f.status == CONFLICT for f in a.checks))

    def test_no_automatic_letter_without_requirement(self):
        for statement in (None, "Write a two-page memo.", "Prepare a one-page summary."):
            a = text_audit(
                ["Dear Terry,\nWe present our proposal.", "We propose more research.\nSincerely,"],
                statement,
            )
            self.assertFalse(a.by("letter.pages"))

    def test_ambiguous_signoff(self):
        a = text_audit(
            [
                "Dear colleagues,\nAn introduction to the model.\nSincerely,",
                "Sincerely,\nCould be a second letter.",
            ],
            "Write a one-page letter.",
        )
        self.assertEqual(a.by("letter.pages")[0].status, SKIP)

    def test_missing_text(self):
        a = text_audit(["", ""])
        self.assertEqual(len(a.by("text.sparse")), 2)
        self.assertEqual(len(judge(a)), 1)
        self.assertEqual(judge(a)[0]["dimension"], "文本覆盖")

    def test_observe_without_executing(self):
        a = text_audit(["![x](https://example.invalid)\n<script>test</script>\nTODO"])
        self.assertNotIn("<script>", render_md(a))
        self.assertIn(
            r"\!", render_md(text_audit(["!Hello, Recommendation: <script>test</script> **bold**."]))
        )
        self.assertEqual(a.by("text.placeholder")[0].status, ASK)

    def test_ai_count(self):
        q = "Your PDF solution of no more than 2 total pages. AI Use Report (If used does not count toward the limit.)"
        a = text_audit(
            [
                "Summary and introductory materials.",
                "Contents\nReport on Use of AI .......3\nConclusion",
                "Report on Use of AI Tools\nUsage and verification notes.",
            ],
            q,
        )
        self.assertEqual(a.facts["page_budget"]["value"], "2")
        self.assertFalse(a.by("pages.limit"))
        a = text_audit(
            [
                "Summary and introductory materials.",
                "Numerical analysis and discussion.",
                "References\n[1] Text of the first paper.",
            ],
            q,
        )
        self.assertEqual(a.by("pages.limit")[0].status, ASK)

    def test_refs(self):
        a = text_audit(
            [
                "We use a trend estimator [1] and alternative [4].",
                "References\n[1] Actual entry in local example.",
            ]
        )
        self.assertEqual(len(a.by("refs.unresolved")), 1)

    def test_superscript(self):
        def coord(x, y, w, h):
            return dict(xMin=x, xMax=x + w, yMin=y, yMax=y + h)

        words = [("=", {}), ("10", coord(1, 9, 10, 10)), ("4", coord(11, 9, 4, 10)), ("tons", {})]
        self.assertEqual(raised_tons(words), [])
        words[2] = ("4", coord(11, 7, 4, 6))
        self.assertEqual(raised_tons(words), [("=", 4)])

    def test_safe_output(self):
        a = text_audit(["An example of a perfectly ordinary paper."])
        with tempfile.TemporaryDirectory() as w:
            a.doc.name = "../x/!@ Title \n (#1) .pdf"
            out1, out2 = save(a, w), save(a, w)
            self.assertEqual(out1.parent, Path(w).resolve())
            self.assertNotEqual(out1, out2)
            self.assertEqual(json.loads((out1 / "证据.json").read_text()), data(a))

    def test_row_labels(self):
        a = text_audit(
            [
                "Year   Material    Staff    Total\n2026    4.1     7.2     11.3\n2027     5.0    6.0     18.8"
            ]
        )
        self.assertEqual([h.status for h in a.by("table.sum")], [OK, ASK])

    def test_ocr_not_math(self):
        a = Audit(
            Paper(
                "q", "x", {1: ""}, ocr={1: "Example synthetic scan with digits\n20.00 + 30.00 = 999.00"}
            )
        )
        overview(a)
        elementary(a)
        self.assertFalse(a.by("arith.mismatch"))
        self.assertTrue(a.index[0]["ocr"])

    def test_unknown_unit(self):
        a = text_audit(["Mass equivalence in one sentence.\n2.50 kg + 10.0 km = 12.5 kg"])
        self.assertFalse(a.by("units.sum"))

    def test_markup(self):
        a = text_audit(["We recommend <b>this</b> and ![images](https://example.invalid) as a test."])
        output = render_md(a)
        self.assertNotIn("<b>", output)
        self.assertNotIn("![images]", output)

    def test_invalid_files(self):
        with tempfile.TemporaryDirectory() as w:
            f = Path(w) / "notpdf.pdf"
            f.write_text("not a document")
            with self.assertRaises(ValueError):
                Paper.read(f)
            with self.assertRaises(ValueError):
                Paper.read(Path(w))
            with self.assertRaises(ValueError):
                Paper.read("https://example.invalid/x.pdf")


class Numerical(unittest.TestCase):
    def test_capacity(self):
        self.assertEqual(first_year(D(1000), D(".5"), D(200)), (D(500), D(300), D(".8")))
        self.assertEqual(first_year(D(1000), D(".8"), D(200))[1], 0)
        self.assertEqual(rounded_total("70.0", "10.0", D(1000), D(50))[2], D("197.0"))

    def test_different_inputs(self):
        self.assertEqual(flow(D(9000), D(100), D(50), D(".1")), D(45))
        self.assertEqual(blend(D(80), D(120), D(".8")), D(88))
        self.assertIsNone(optimize(D(1000), D(50), D(23), D(1), D(1)))

    def test_optimum_against_grid(self):
        rnd = random.Random(198)
        for _ in range(15):
            mass = D(rnd.randrange(30000, 98000))
            cap = D(rnd.randrange(100, 300))
            b = D(rnd.randrange(45, 95))
            wc = D(rnd.randrange(5, 95)) / 100
            wt = 1 - wc
            k, x, t, z = optimize(mass, cap, b, wc, wt)

            # Independent discrete search over the whole domain and both branches.
            def score(y):
                vmax = mass / cap
                vmin = 1 / (1 / vmax + 1 / b)
                yy = max(mass * y / cap, b * (1 - y))
                return wc * (1 - y) ** 2 + wt * ((yy - vmin) / (vmax - vmin)) ** 2

            self.assertAlmostEqual(float(z), float(score(x)), 12)
            best = min(score(D(i) / 5000) for i in range(5001))
            self.assertLessEqual(z, best + D("1e-20"))
            self.assertLess(float(best - z), 1e-6)
