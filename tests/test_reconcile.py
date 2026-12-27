"""Synthetic reviews, permuted tables and independent grid readings. No private fixtures."""

import itertools
import json
import sys
import unittest
from copy import deepcopy
from decimal import Decimal as D
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from bounds import bounds
from deep import blank
from evaluate import evaluate_text
from evidence import ASK, CONFLICT, LIMIT, OK, Audit, Paper, overview
from methods import independence
from reconcile import native_caption, polish_visual, reconcile
from sensitivity import cell, inputs, inspect_grid
from tables import plan_tables

HEAD = "Scenario   Total Cost (USD) Duration (Years) Composite Index Z"
ROWS = [
    "East Gate       15.000 Million   7.31   0.12",
    "West Gate       9.205 Million    9.02   0.58",
    "Hybrid (Blue + Red)    11.025 Million    8.00   0.07",
]


def audit(text, q=""):
    a = Audit(Paper("demo", "abc", {1: text}), Paper("q", "def", {1: q}) if q else None)
    overview(a)
    bounds(a)
    return a


class Captions(unittest.TestCase):
    def test_truncated_label_uses_only_matching_page_text(self):
        text = "  Figure 30: Seasonal reservoir inflow and uncertainty.\nOther text"
        self.assertEqual(
            native_caption("Figure 30: Seasonal reservoir inf", text),
            "Figure 30: Seasonal reservoir inflow and uncertainty.",
        )
        for label in (
            "Figure 3: Seasonal reservoir inf",
            "Table 30: Seasonal reservoir inf",
            "Figure 30: Other lake",
        ):
            self.assertEqual(native_caption(label, text), label)

    def test_split_columns_and_ambiguous_labels(self):
        raw = "Figure 2: Wind       Figure 3: Rainfall fre-\n                     quency over time"
        label = "Figure 3: Rainfall frequency"
        self.assertEqual(native_caption(label, raw), "Figure 3: Rainfall frequency over time")
        self.assertEqual(native_caption(label, raw + "\n" + raw), label)

    def test_missing_sentence_is_not_completed_by_guessing(self):
        item = dict(
            label="图 6：产品收益曲线", observation="图里写了一个比例，但单位是…", unconfirmed=["30"]
        )
        polish_visual(item, "")
        self.assertTrue(item["incomplete"])
        self.assertFalse(item["unconfirmed"])
        self.assertNotIn("比例", item["observation"])


class TableChecks(unittest.TestCase):
    def test_permutation_and_magnitude(self):
        for rows in itertools.permutations(ROWS):
            (table,) = plan_tables("\n".join([HEAD, *rows]))
            self.assertEqual(table.cost_unit, "Million USD")
            self.assertEqual(table.winners("cost")[0].name, "West Gate")
            self.assertEqual(table.winners("time")[0].name, "East Gate")
            self.assertEqual(table.winners("score")[0].name, "Hybrid (Blue + Red)")
            self.assertIn("15.000 Million USD", table.summary())

    def test_tie_is_reported(self):
        text = "方案    成本（万元）   工期（天）\nA    65.4   3.1\nB    65.4   5.0"
        (table,) = plan_tables(text)
        self.assertIn("A、B", table.summary())
        self.assertEqual(len(audit(text).by("frontier.dominated")), 1)

    def test_ambiguous_rows_abstain(self):
        for bad in (
            ROWS[0],
            ROWS[2].replace("Million", "Thousand"),
            ROWS[2].replace("Million", ""),
            "Other     N/A    8.00    0.29",
            "Other     14 Million   4.0",
            "Other     5    12 Million    4.0   0.16",
            "Total     19 Million   4.0   0.99",
        ):
            with self.subTest(row=bad):
                self.assertFalse(list(plan_tables("\n".join([HEAD, *ROWS[:2], bad]))))

    def test_original_text_beats_visual_ranking(self):
        a = audit("\n".join(["Table 9: Illustrative scenarios", HEAD, *ROWS]))
        d = blank(a, "deep")
        d["coverage"]["visual_pages"] = [1]
        d["visuals"] = [{"page": 1, "observation": "East Gate 费用最低。"}]
        v = reconcile(a, d)["visuals"][0]
        self.assertEqual(v["origin"], "table_text")
        self.assertIn("费用最低为 West Gate", v["observation"])
        self.assertNotIn("East Gate 费用最低", v["observation"])
        self.assertEqual(d["coverage"]["table_pages"], [1])
        self.assertEqual(reconcile(a, deepcopy(d)), d)

    def test_missing_visual_recovered_only_if_page_reviewed(self):
        a = audit("\n".join([HEAD, *ROWS]))
        d = blank(a, "deep")
        self.assertFalse(reconcile(a, d)["visuals"])
        d["coverage"].update(visual_pages=[1], visual_skipped=[1])
        self.assertTrue(reconcile(a, d)["visuals"])
        self.assertEqual(d["coverage"]["visual_skipped"], [])

    def test_multiple_tables_on_one_page(self):
        text = "\n".join([HEAD, *ROWS, "Table 8: New data", HEAD, *reversed(ROWS)])
        self.assertEqual(len(list(plan_tables(text))), 2)
        a = audit(text)
        d = blank(a, "deep")
        d["coverage"]["visual_pages"] = [1]
        self.assertEqual(reconcile(a, d)["visuals"], [])

    def test_no_numeric_ranking_from_ocr(self):
        a = audit("")
        a.doc.ocr[1] = "\n".join([HEAD, *ROWS])
        d = blank(a, "deep")
        d["coverage"]["visual_pages"] = [1]
        self.assertFalse(reconcile(a, d)["visuals"])


class Reconciliation(unittest.TestCase):
    def test_challenge_does_not_confuse_unrelated_warning_with_hit(self):
        cases = json.loads(Path(__file__).with_name("challenge.json").read_text(encoding="utf-8"))
        for label, rule, control, mutation, *q in cases:
            with self.subTest(label=label):
                self.assertFalse(evaluate_text(control, *q))
                self.assertIn(rule, evaluate_text(mutation, *q))

    def test_letter_keeps_sources_and_points_to_both_pages(self):
        a = Audit(
            Paper("a", "id", {1: "Dear Board,\nOur recommendation.", 2: "Sincerely,\nThe committee."}),
            Paper("b", "q", {1: "1. Write a one-page letter to the board."}),
        )
        overview(a)
        d = blank(a, "deep")
        refs = [{"page": 1, "text": "Dear Board,"}, {"page": 2, "text": "Sincerely,"}]
        d["tasks"][0].update(refs=refs, answer="满足了一页信的要求。")
        task = reconcile(a, d)["tasks"][0]
        self.assertEqual(task["rule_id"], "letter.pages")
        self.assertEqual(task["status"], CONFLICT)
        self.assertEqual(task["refs"], refs)
        self.assertEqual(task["rule_pages"], [1, 2])
        self.assertNotIn("满足了", task["answer"])

    def test_task_and_evidence_must_align(self):
        a = audit(
            "总需求：870 件\n日运力：200 件/天\n计划工期：4 天", "问题一：计算交付期限\n问题二：估计销量"
        )
        d = blank(a, "deep")
        d["tasks"][1].update(answer="论文未提供此数值。", status="有对应证据")
        one, two = reconcile(a, d)["tasks"]
        self.assertIn("差 70", one["answer"])
        self.assertEqual(one["status"], LIMIT)
        self.assertNotIn("rule_id", two)
        self.assertEqual(two["status"], "需补证")
        self.assertNotIn("论文未提供", two["answer"])

    def test_nonunique_or_compatible_check_does_not_overwrite(self):
        a = audit("Study of operating hours.", "1. Estimate the earliest feasible finish.")
        for status in (OK, LIMIT):
            a.add("capacity.deadline", status, [1], "check", "proof", "next")
            d = blank(a, "deep")
            self.assertNotIn("rule_id", reconcile(a, d)["tasks"][0])

    def test_conditional_commitments_are_not_hard_deadlines(self):
        text = "A fleet ships 145 boxes per day at most. We guarantee delivery of 500 boxes in three days"
        self.assertEqual(audit(text).by("capacity.deadline")[0].status, LIMIT)
        for altered in (
            "Each fleet ships" + text.split("ships")[1],
            text + " with another ferry.",
            text.replace("500 boxes", "500 kits"),
            text.replace("at most", "on average"),
        ):
            self.assertFalse(audit(altered).by("capacity.deadline"))

    def test_independence_context(self):
        claim = "The heat map confirms independence."
        for negative in (
            "It is wrong to assert: ",
            "Counterexample: ",
            "We avoid the misleading claim: ",
        ):
            a = audit(negative + claim)
            independence(a)
            self.assertFalse(a.by("logic.independence"))
        a = audit("此热力图证明两个参数相互独立。")
        independence(a)
        self.assertTrue(a.by("logic.independence"))

    def test_independence_is_a_question(self):
        for s in ("The heatmap confirms statistical independence.", "热力图的横纵分层证明两者独立。"):
            a = audit(s)
            independence(a)
            (item,) = a.by("logic.independence")
            self.assertEqual(item.status, ASK)
            self.assertIn("1/4", item.proof)
        for s in (
            "This heatmap does not establish independence.",
            "热图能否证明统计独立？",
            "The heatmap confirms independence?",
            "We avoid stating that a heatmap proves independence.",
        ):
            a = audit(s)
            independence(a)
            self.assertFalse(a.by("logic.independence"))


def synthetic_grid():
    # Both axes deliberately use an order different from the input lists.
    def word(text, x, y, **attrs):
        return dict(text=text, x=x, y=y, confidence=1, **attrs)

    words = [
        word("Expected Time (Years)", 0.36, 0.1),
        word("Rocket Failure Rate", 0.36, 0.90),
        word("Elevator Failure Rate (failures/year)", 0.19, 0.40, rotated=True),
    ]
    for i, tick in enumerate(["0.06", "0.04", "0.02"]):
        words.append(word(tick, 0.26 + i * 0.1, 0.87))
    for j, tick in enumerate(["1.3", "0.9", "0.2"]):
        words.append(word(tick, 0.21, 0.25 + j * 0.21))
        for i in range(3):
            words.append(word(str(74 + j * 10 + i) + ".5", 0.26 + i * 0.1, 0.25 + j * 0.21))
    return words


def synthetic_source():
    pages = {
        1: "Risk parameters: pfail = 4% with intensity λ = 0.2 times/year.",
        2: "\n".join(
            [
                "Table 9: Simulation comparison",
                HEAD,
                *ROWS,
                "",
                "Robust plan recommended with xrobust ≈ 43%.",
            ]
        ),
        3: "For optimal allocation x = 0.431 we vary rocket failure rate pfail ∈ {0.02,0.04,0.06} "
        "and elevator failure rate λfail ∈ {0.2,0.9,1.3} failures/year.",
        4: "Figure 33: Heatmap of performance.",
    }
    return Paper("dummy", "abc", pages, Path("unused.pdf"))


class Grid(unittest.TestCase):
    def test_tick_based_lookup(self):
        spec = inputs(synthetic_source())
        self.assertEqual((spec["figure"], spec["time"]), ("33", D("8.00")))
        self.assertEqual(cell(synthetic_grid(), spec), D("95.5"))
        spec.update(p=D("0.06"), lam=D("1.3"))
        self.assertEqual(cell(synthetic_grid(), spec), D("74.5"))

    def test_incomplete_or_duplicated_cells(self):
        spec = inputs(synthetic_source())
        words = synthetic_grid()
        for i in range(len(words)):
            self.assertIsNone(cell(words[:i] + words[i + 1 :], spec))
            self.assertIsNone(cell(words + [words[i]], spec))
        words[-2]["confidence"] = 0.6
        self.assertIsNone(cell(words, spec))

    def test_ambiguous_premises(self):
        for page, before, after in (
            (1, "4%", "5%"),
            (1, "0.2 times/year", "0.2 times/month"),
            (2, "0.12", "0.07"),
            (2, "Years", "days"),
            (3, "0.04", "0.08"),
        ):
            doc = synthetic_source()
            doc.pages[page] = doc.pages[page].replace(before, after)
            self.assertIsNone(inputs(doc))
        doc = synthetic_source()
        doc.pages[5] = doc.pages[4]
        self.assertIsNone(inputs(doc))

    @patch("sensitivity.sys.platform", "darwin")
    @patch("sensitivity.crop_box", return_value=(550, 170, 380))
    def test_double_read_required_and_always_tentative(self, _):
        for other, expected in (("95.5", True), ("95.3", False), ("unknown", False)):
            a = Audit(synthetic_source())
            alternate = synthetic_grid()
            alternate[-2]["text"] = other
            with patch("sensitivity.chart_words", side_effect=[synthetic_grid(), alternate]):
                inspect_grid(a)
            self.assertEqual(bool(a.checks), expected)
            if expected:
                (check,) = a.checks
                self.assertEqual(check.status, ASK)
                self.assertEqual(check.pages, [1, 2, 3, 4])
                self.assertIn("87.50", check.proof)
