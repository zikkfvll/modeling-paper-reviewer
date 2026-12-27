"""Regenerate the public example only from the built-in, fictional exercise."""

import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from deep import analyze
from example import exercise
from report import data, markdown, verify_originals
from review import ROOT, audit_pdf


def main():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        paper, problem = root / "paper.pdf", root / "problem.pdf"
        doc, q = exercise()
        paper.write_bytes(doc)
        problem.write_bytes(q)
        a = audit_pdf(paper, problem, enable_ocr=False)
        result = analyze(a, progress=lambda p, s: print(p, s, flush=True), temp_root=root)
        verify_originals(a)
        if result["state"] != "done" or len(result["panels"]) != 4 or len(result["tasks"]) != 3:
            raise SystemExit("示例未完成，保留旧版本。" + str(result["warnings"]))
        document = data(a, result)
        public = json.dumps(document, ensure_ascii=False, indent=2)
        dest = ROOT / "examples" / "review.json"
        dest.parent.mkdir(exist_ok=True)
        dest.write_text(public + "\n", encoding="utf-8")
        dest.with_suffix(".md").write_text(markdown(document), encoding="utf-8")
        print("已生成虚构演示报告。")


if __name__ == "__main__":
    main()
