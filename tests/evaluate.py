"""Reproducible paired checks. Semantic mode needs a real local MLX installation."""

import argparse
import json
import random
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "src"))

from bounds import bounds
from deep import Reviewer
from evidence import ASK, CONFLICT, LIMIT, Audit, Paper, elementary, mixed_totals, narrative, overview
from local_model import LocalModel
from methods import independence, method_checks, optimality
from sums import extra_checks
from transport import transport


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


def run(path, reviewer=None):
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
            hits = evaluate_text(wrong if bad else good, *question)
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
    args = p.parse_args()
    if args.challenge:
        run(HERE / "challenge.json")
    elif args.semantic:
        a = Audit(Paper("test", "test", {1: "Fictional material only."}))
        run(HERE / "semantic_pairs.json", Reviewer(a, LocalModel(), lambda *_: None))
    else:
        for name in ("pairs", "holdout", "finalcheck", "deep_pairs"):
            run(HERE / (name + ".json"))
