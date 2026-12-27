"""Reproducible paired checks. Semantic mode needs a real local MLX installation."""

import argparse
import json
import random
import sys
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "src"))

from bounds import bounds
from deep import Reviewer
from evidence import ASK, CONFLICT, LIMIT, Audit, Paper, elementary, mixed_totals, narrative, overview
from local_model import LocalModel
from methods import independence, method_checks, optimality
from pdf_report import available, fonts
from review import audit_pdf
from sums import extra_checks
from transport import transport

GROUPS = ("pairs", "holdout", "finalcheck", "deep_pairs")


def write_pdf(path, text):
    """Lay out only the synthetic fixtures, preserving table spacing and explicit breaks."""
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.utils import simpleSplit
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.pdfgen.canvas import Canvas

    if "FixtureSC" not in pdfmetrics.getRegisteredFontNames():
        normal, _, index = fonts()
        pdfmetrics.registerFont(TTFont("FixtureSC", normal, subfontIndex=index))
    writer = Canvas(str(path), pagesize=A4, invariant=True)
    for number, body in enumerate(text.split("\f"), 1):
        writer.setFont("Helvetica", 10)
        writer.drawString(48, 796, "Synthetic study / transport and public policy")
        writer.drawRightString(542, 796, str(number))
        writer.line(48, 780, 542, 780)
        y = 733
        for line in body.splitlines():
            face = "Courier" if line.isascii() else "FixtureSC"
            width = pdfmetrics.stringWidth(line, face, 11)
            if width > 486 and line.isascii() and "   " not in line:
                size, rows = 11, simpleSplit(line, face, 11, 468)
            else:
                size, rows = min(11, 11 * 480 / max(1, width)), [line]
            writer.setFont(face, size)
            for row in rows:
                if size < 5.6 or y < 48:
                    raise ValueError("合成样例超出单页排版范围，请检查测试数据。")
                writer.drawString(48, y, row)
                y -= 21
            y -= 7
        writer.showPage()
    writer.save()


def evaluate_pdf(text, question=None):
    with TemporaryDirectory(prefix="review-fixture-") as tmp:
        paper = Path(tmp) / "paper.pdf"
        problem = Path(tmp) / "problem.pdf" if question else None
        write_pdf(paper, text)
        if problem:
            write_pdf(problem, question)
        audit = audit_pdf(paper, problem, enable_ocr=False)
        return [r.rule for r in audit.checks if r.status in (ASK, CONFLICT, LIMIT)]


def evaluate_text(text, question=None):
    doc = Paper("paper.pdf", "a", dict(enumerate(text.split("\f"), 1)))
    a = Audit(doc, Paper("problem.pdf", "b", {1: question}) if question else None)
    for fn in [
        overview,
        elementary,
        narrative,
        mixed_totals,
        extra_checks,
        bounds,
        method_checks,
        optimality,
        independence,
        transport,
    ]:
        fn(a)
    return [r.rule for r in a.checks if r.status in (ASK, CONFLICT, LIMIT)]


def run(path, reviewer=None, evaluate=evaluate_text):
    pairs = json.loads(path.read_text(encoding="utf-8"))
    corpus = [(row, bad) for row in pairs for bad in (0, 1)]
    random.Random(404).shuffle(corpus)
    counts = Counter()
    for row, bad in corpus:
        if reviewer:
            name, original, *variants = row
            hits = not reviewer.supported([{"text": original}], variants[bad])
        else:
            name, label, good, wrong, *question = row
            hits = evaluate(wrong if bad else good, *question)
            if path.stem == "challenge" and bad:
                # An unrelated warning must not turn a missed mutation into a hit.
                hits = [rule for rule in hits if rule == label]
        tag = [["TN", "FP"], ["FN", "TP"]][bad][int(bool(hits))]
        counts[tag] += 1
        print(tag, name, "改错" if bad else "原句", hits, flush=True)
    print(
        path.name,
        dict(sorted(counts.items())),
        f"误报 {counts['FP']}/{len(pairs)}，漏报 {counts['FN']}/{len(pairs)}",
        flush=True,
    )
    return counts


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    flags = p.add_mutually_exclusive_group()
    flags.add_argument("--semantic", action="store_true")
    flags.add_argument("--challenge", action="store_true")
    flags.add_argument("--pdf", action="store_true", help="将五组样例排成 PDF，通过 Poppler 复测")
    args = p.parse_args()
    if args.pdf:
        if not available():
            p.error("PDF 回归需要 ReportLab 和支持的中文字体。可先运行 scripts/doctor.py。")
        total = Counter()
        for name in (*GROUPS, "challenge"):
            total.update(run(HERE / (name + ".json"), evaluate=evaluate_pdf))
        print(f"共 {sum(total.values())} 份合成论文 PDF", dict(sorted(total.items())))
        sys.exit(int(bool(total["FP"] or total["FN"])))
    elif args.challenge:
        run(HERE / "challenge.json")
    elif args.semantic:
        a = Audit(Paper("test", "test", {1: "Fictional material only."}))
        run(HERE / "semantic_pairs.json", Reviewer(a, LocalModel(), lambda *_: None))
    else:
        for name in GROUPS:
            run(HERE / (name + ".json"))
