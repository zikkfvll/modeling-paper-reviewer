"""End-to-end rule and provenance tests. No model weights needed."""

import json
import shutil
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from corpus import Excerpt, chunks, excerpts, task_groups
from deep import Reviewer, analyze, checked, get_refs, qualitative, visual_pages
from evaluate import evaluate_text
from evidence import Audit, Paper, compact, filehash
from example import exercise
from local_model import choice, obj, string
from methods import optimality
from report import data, markdown, verify_originals
from review import ROOT, audit_pdf


class Grounding(unittest.TestCase):
    def test_chunking_keeps_every_excerpt_once(self):
        pages = {p: ("The constant limit is binding. 这是独立的主张。" * 34) for p in range(1, 8)}
        rows = excerpts(Paper("test", "id", pages))
        groups = list(chunks(rows, 800))
        self.assertGreater(len(groups), 7)
        self.assertEqual([x for group in groups for x in group], rows)
        for r in rows:
            self.assertIn(r.text, compact(pages[r.page]))
        self.assertEqual(len(set(r.id for r in rows)), len(rows))

    def test_problem_requirements_include_continuation_and_stop(self):
        q = Paper(
            "test",
            "id",
            {
                1: "Warmup.\n1. Propose a plan",
                2: "for the next quarter.\n2. Estimate costs.\nYour PDF solution should include:\n1. Title.",
            },
        )
        groups = task_groups(q)
        self.assertEqual([len(g) for g in groups], [2, 1])
        self.assertEqual(groups[0][1].page, 2)
        self.assertNotIn("Title", repr(groups))
        self.assertFalse(task_groups(None))

    def test_chinese_and_bullets(self):
        for s in (
            "问题一：推断需求\n问题二：比较两方案",
            "（1）计算回收量\n（2）给出误差表",
            "• Estimate sales\n• Compare models",
        ):
            self.assertEqual(len(task_groups(Paper("test", "a", {1: s}))), 2)

    def test_sources_are_looked_up_not_copied(self):
        rows = [Excerpt("P4.5", 4, "实测共 320 人。")]
        item = {"ref": "P4.5", "text": "伪造片段", "page": 1}
        self.assertEqual(get_refs(item, rows), [rows[0].export()])
        for bad in ("P1.1", "Q4.5", "../../file", "无"):
            with self.assertRaises(ValueError):
                get_refs({"ref": bad}, rows)
        self.assertEqual(get_refs({"ref": "无"}, rows, allow_empty=True), [])

    def test_number_and_markup_guard(self):
        refs = [dict(text="Total cost: 1,200.50 USD. Accuracy 90%.")]
        for candidate in (
            "成本是 4000 美元",
            "准确率 95%",
            "<img onerror=bad>",
            "https://example.invalid",
        ):
            with self.assertRaises(ValueError):
                checked(["claim"], {"claim": candidate}, refs)
        text = "稿件的成本为 1200.50 美元。"
        self.assertEqual(checked(["claim"], {"claim": text}, refs)["claim"], text)

    def test_retry_schema(self):
        schema = qualitative(obj(kind=choice(["可检验", "无依据"]), question=string(64)))
        self.assertEqual(schema["properties"]["kind"]["enum"][1], "无依据")
        self.assertNotRegex("提升 99% 是否足够？", schema["properties"]["question"]["pattern"])

    def test_ocr_used_for_search_not_arithmetic(self):
        doc = Paper("scan", "a", {1: ""}, ocr={1: "This trial used data from exactly one clinic."})
        rows = excerpts(doc)
        self.assertTrue(rows[0].export()["ocr"])
        self.assertIn("clinic", rows[0].text)

    def test_cut_off_visual_gets_one_short_second_read(self):
        engine = Mock()
        reviewer = Reviewer(Audit(Paper("example", "id", {1: "A figure."})), engine, lambda *_: None)
        page = dict(label="Figure 8: Daily sunlight", observation="A" * 132)
        engine.ask.return_value = {"observation": "两条曲线在峰值附近交叉。"}
        reviewer.reread(page, "input.png")
        self.assertEqual(page["observation"], engine.ask.return_value["observation"])
        reviewer.reread(page, "input.png")
        engine.ask.assert_called_once()
        self.assertEqual(engine.ask.call_args.kwargs["image"], "input.png")
        page["observation"] = "A" * 132
        engine.ask.return_value = {"observation": "图中标明最高值是 999。"}
        reviewer.reread(page, "input.png")
        self.assertTrue(page["observation"].endswith("…"))
        self.assertNotIn("999", page["observation"])

    def test_repeated_tail_is_not_confused_with_a_skipped_page(self):
        rows = [Excerpt("P1.8", 1, "q q q q q q q q q q q q")]
        r = Reviewer(Audit(Paper("x", "abc", {1: "Text."})), Mock(), lambda *_: None)
        r.inspect(rows)
        self.assertTrue(r.result["warnings"])
        r.result["warnings"].clear()
        r.coverage["text_pages"] = [1]
        r.inspect(rows)
        self.assertFalse(r.result["warnings"])
        self.assertEqual(r.coverage["repeated_text_pages"], [1])
        r.inspect([Excerpt("P1.9", 1, "0 0 0 0 0 0 0 0 0 0")])
        self.assertTrue(r.result["warnings"])

    def test_quantity_repair_cannot_add_a_new_value(self):
        engine = Mock()
        r = Reviewer(Audit(Paper("x", "abc", {1: "Text."})), engine, lambda *_: None)
        fields = {"comment": "建议将处理量提高至约 件。"}
        refs = [{"text": "The target is around 750 kits per working day."}]
        engine.ask.return_value = {"comment": "目标为每日 950 件。"}
        with self.assertRaises(ValueError):
            r.repair_quantities(fields, refs)
        engine.ask.return_value = {"comment": "目标为每个工作日约 750 件。"}
        r.repair_quantities(fields, refs)
        self.assertIn("750", fields["comment"])
        r.repair_quantities(fields, refs)
        self.assertEqual(engine.ask.call_count, 2)

    def test_missing_threshold_in_a_suggestion_is_rephrased_from_the_sources(self):
        engine = Mock()
        r = Reviewer(Audit(Paper("x", "abc", {1: "Text."})), engine, lambda *_: None)
        refs = [{"text": "The slower ferry costs 15% less on calm days."}]
        engine.ask.side_effect = [
            dict(
                kind="具体主张",
                title="延误压力测试",
                reason="停航影响成本。",
                action="检验延误超过 百分比时的价差。",
            ),
            dict(action="逐步延长停航时间，比较两条航线的总费用。"),
        ]
        result = r.focused(refs, "敏感性")
        self.assertEqual(result["action"], "逐步延长停航时间，比较两条航线的总费用。")
        self.assertIn(refs[0]["text"], engine.ask.call_args.args[1])
        self.assertNotIn("超过 百分比", engine.ask.call_args.args[1])
        self.assertEqual(engine.ask.call_count, 2)

    def test_missing_threshold_cannot_borrow_a_number_or_survive_a_failed_rewrite(self):
        engine = Mock()
        r = Reviewer(Audit(Paper("x", "abc", {1: "Text."})), engine, lambda *_: None)
        refs = [{"text": "The batch contains 15 containers."}]
        fields = {"question": "占比低于 个百分点后会怎样？"}
        for bad in (
            "占比低于 15% 后会怎样？",
            "占比低于 百分比后会怎样？",
            "若占比低于百分之十会怎样？",
            "test_method",
        ):
            engine.ask.return_value = {"question": bad}
            with self.assertRaises(ValueError):
                r.repair_quantities(fields, refs)
        with self.assertRaises(ValueError):
            r.repair_quantities(fields, [])
        r.repair_quantities({"action": "检验变化率超过 百分比上限时的响应。"}, refs)
        r.repair_quantities({"reason": "总费用高于 个体费用。"}, refs)
        self.assertEqual(engine.ask.call_count, 4)

    def test_qualitative_selection(self):
        class Stub:
            name = "test-only"

            def ask(self, *args, **kwargs):
                return {"verdict": "B"}

        r = Reviewer(
            Audit(Paper("x", "id", {1: "We use a constant population."})), Stub(), lambda *_: None
        )
        self.assertFalse(r.supported([dict(text="test")], "false claim"))
        self.assertEqual(r.coverage["screened"], 1)

    def test_arithmetic_survives_unavailable_model(self):
        a = Audit(Paper("doc", "a", {1: "10.00 + 5.00 = 32.00"}))
        with patch("deep.LocalModel", side_effect=RuntimeError("private test string")):
            d = analyze(a)
        self.assertEqual(d["state"], "failed")
        self.assertNotIn("private test string", str(d))
        self.assertFalse(d["panels"])
        self.assertEqual(analyze(a, "rules")["state"], "rules")
        with self.assertRaises(ValueError):
            analyze(a, "http://example.invalid")

    def test_no_fabricated_panel_for_blank_document(self):
        a = Audit(Paper("doc", "a", {1: ""}))

        class Never:
            name = "unused"

            def ask(self, *args, **kwargs):
                raise AssertionError("No excerpt")

        d = analyze(a, engine=Never(), visual=False)
        self.assertEqual(d["state"], "failed")
        self.assertFalse(d["reviews"])
        self.assertFalse(d["panels"])


class BoundaryRules(unittest.TestCase):
    def test_frozen_pairs(self):
        for group in ["pairs", "holdout", "finalcheck", "deep_pairs"]:
            pairs = json.loads((ROOT / "tests" / (group + ".json")).read_text(encoding="utf8"))
            for name, _, good, bad, *q in pairs:
                with self.subTest(group=group, case=name):
                    self.assertEqual(evaluate_text(good, *q), [])
                    self.assertTrue(evaluate_text(bad, *q))

    def test_ambiguous_capacity(self):
        for sample in [
            "总需求：900 件\n日运力：100 箱/天\n计划工期：1 天",
            "总需求：500 单\n日运力：400 单/天\n供应链尚未给出\n计划工期：1 天",
            "总需求：500 件\n日运力：400 件/天\n计划工期：1 天\n总需求：200 件",
            "Each truck handles at most 10 orders per day, so 60 orders can be completed in two days.",
            "每天最多处理100件，因此500件可在三天内完成？",
            "It ships at most 50 boxes each day, so 200 boxes can be shipped in two days with outside help.",
            "A bus handles up to 50 kits per day, so 150 orders can be completed in two days.",
        ]:
            self.assertNotIn("capacity.deadline", evaluate_text(sample))

    def test_prose_limits(self):
        cases = [
            "每天最多处理100件，因此500件可在三天内完成。",
            "A depot ships up to 89 boxes per day, hence 180 boxes can be delivered within two days.",
        ]
        for s in cases:
            self.assertIn("capacity.deadline", evaluate_text(s))

    def test_optimality_qualifiers_and_counterexample(self):
        base = "We ignore external shocks so a local optimum is the global optimum."
        a = Audit(Paper("test", "abc", {1: base}))
        optimality(a)
        self.assertTrue(a.by("logic.optimality"))
        self.assertFalse(evaluate_text(base + " A convex feasible set and concavity ensure this."))
        self.assertFalse(evaluate_text("忽略外部冲击不代表局部最优就是全局最优。"))

        def f(x):
            return max(1 - (x - 1) ** 2, 2 - (x - 4) ** 2)

        self.assertTrue(all(f(x) < f(1) for x in [0.99, 0.9, 1.1, 1.01]))
        self.assertEqual(f(4) - f(1), 1)

    def test_negatives_not_accused(self):
        for text in [
            "Avoid saying correlation alone proves causality.",
            "We never tuned parameters on the test set. We used the same test set for final accuracy.",
            "请避免将相关性直接证明因果关系写入结论。",
            "The local optimum is the global optimum because the objective is convex.",
        ]:
            self.assertFalse(evaluate_text(text))


@unittest.skipUnless(shutil.which("pdftotext"), "Poppler required")
class Exercise(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.paper, self.q = Path(folder.name) / "a.pdf", Path(folder.name) / "q.pdf"
        p, q = exercise()
        self.paper.write_bytes(p)
        self.q.write_bytes(q)
        self.a = audit_pdf(self.paper, self.q, False)

    def test_demo_rules(self):
        self.assertEqual(len(self.a.index), 3)
        self.assertEqual(visual_pages(self.a), [2, 3])
        self.assertEqual(len(task_groups(self.a.question)), 3)
        self.assertTrue(self.a.by("validation.reuse"))
        proof = self.a.by("capacity.deadline")[0].proof
        for token in ["1,800", "1,440", "360", "5 天", "1,080"]:
            self.assertIn(token, proof)
        self.assertEqual(len(self.a.by("frontier.dominated")), 1)
        self.assertIn("50 USD", self.a.by("frontier.dominated")[0].proof)

    def test_sample_only_matches_exercise(self):
        d = json.loads((ROOT / "examples/review.json").read_text(encoding="utf8"))
        self.assertEqual(d["source"]["sha256"], filehash(self.paper))
        self.assertEqual(d["problem"]["sha256"], filehash(self.q))
        self.assertEqual(len(d["deep"]["panels"]), 4)
        self.assertEqual(d["deep"]["state"], "done")
        self.assertNotIn("每日仅一艘船航行", markdown(d))
        for category in ["tasks", "reviews", "panels"]:
            for item in d["deep"][category]:
                for ref in item["refs"] + item.get("requirements", []):
                    doc = self.a.question if ref["doc"] == "problem" else self.a.doc
                    self.assertIn(ref["text"], compact(doc.pages[ref["page"]]))

    def test_public_markdown_and_model_record_are_in_sync(self):
        doc = json.loads((ROOT / "examples/review.json").read_text(encoding="utf8"))
        self.assertEqual(markdown(doc), (ROOT / "examples/review.md").read_text(encoding="utf8"))
        self.assertEqual(doc["deep"]["tasks"][0]["rule_id"], "capacity.deadline")
        self.assertEqual(doc["deep"]["tasks"][1]["rule_id"], "frontier.dominated")
        self.assertIn(3, doc["deep"]["coverage"]["table_pages"])
        for task in doc["deep"]["tasks"]:
            if "rule_id" in task:
                (target,) = self.a.by(task["rule_id"])
                self.assertIn(target.proof, task["answer"])
                self.assertEqual(target.pages, task["rule_pages"])

    def test_changed_file_is_detected(self):
        before = filehash(self.paper)
        verify_originals(self.a)
        self.assertEqual(before, filehash(self.paper))
        self.paper.write_bytes(exercise()[1])
        with self.assertRaises(ValueError):
            verify_originals(self.a)
        with self.assertRaises(ValueError):
            audit_pdf(self.paper, self.q)

    def test_unsafe_filename_and_snippet(self):
        self.a.doc.name = '<script>alert("bad")</script>.pdf'
        self.a.checks[0].source = "![bad](https://example.invalid)"
        md = markdown(data(self.a))
        self.assertNotIn("<script>", md)
        self.assertNotIn("![bad]", md)
