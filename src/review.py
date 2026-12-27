#!/usr/bin/env python3
"""Read PDFs, run local checks, and produce a new audit folder."""

import argparse
import subprocess
import sys
import tempfile
from pathlib import Path

from bounds import bounds
from deep import analyze
from evidence import Audit, Paper, elementary, mixed_totals, narrative, overview
from methods import independence, method_checks, optimality
from report import data, render_md, save, totals, verify_originals
from sums import extra_checks
from transport import transport

__all__ = ["audit_pdf", "data", "render_md", "save", "ROOT"]

ROOT = Path(__file__).resolve().parent.parent


def audit_pdf(paper, problem=None, enable_ocr=True):
    a = Audit(Paper.read(paper), Paper.read(problem) if problem else None)
    if a.question and a.question.sha == a.doc.sha:
        raise ValueError("论文与题面相同。请选择不同的题面，或省略题面。")
    a.allow_ocr = enable_ocr
    if enable_ocr:
        a.doc.local_ocr()
        if a.question:
            a.question.local_ocr()
    overview(a)
    elementary(a)
    narrative(a)
    mixed_totals(a)
    extra_checks(a)
    bounds(a)
    method_checks(a)
    optimality(a)
    independence(a)
    transport(a)
    verify_originals(a)
    return a


def main():
    parser = argparse.ArgumentParser(description="本机核验数学建模 PDF，生成中文 Markdown 和证据 JSON。")
    parser.add_argument("paper", nargs="?", help="论文 PDF 文件")
    parser.add_argument("--problem", help="题面 PDF，可省略")
    parser.add_argument("--demo", action="store_true", help="使用内置虚构样稿与题面")
    parser.add_argument("--rules", action="store_true", help="只运行规则核查，无需 MLX")
    parser.add_argument("--no-ocr", action="store_true", help="关闭本机 OCR，包括稀疏页文字和敏感性网格")
    parser.add_argument("--no-vision", action="store_true", help="跳过模型图表解读")
    parser.add_argument("--out", type=Path, default=ROOT / "runs", help="报告父目录，每次创建新目录")
    args = parser.parse_args()
    if args.demo and (args.paper or args.problem):
        parser.error("示例与自选文件不能同时指定。")
    if not (args.demo or args.paper):
        parser.error("请选择论文，或使用 --demo。")

    def progress(pct, label):
        print(f"[{pct:>3}%] {label}", file=sys.stderr, flush=True)

    try:
        with tempfile.TemporaryDirectory(prefix="paper-review-") as tmp:
            if args.demo:
                from example import exercise

                paper, problem = Path(tmp) / "paper.pdf", Path(tmp) / "problem.pdf"
                d, q = exercise()
                paper.write_bytes(d)
                problem.write_bytes(q)
            else:
                paper, problem = args.paper, args.problem
            progress(3, "建立页码索引，核查约束和数值")
            a = audit_pdf(paper, problem, not args.no_ocr)
            result = analyze(
                a, "rules" if args.rules else "deep", progress, tmp, visual=not args.no_vision
            )
            dest = save(a, args.out, result)
    except (ValueError, OSError, subprocess.TimeoutExpired) as exc:
        print(f"未完成审稿。{exc}", file=sys.stderr)
        return 2
    print(f"扫描 {len(a.doc.pages)} 页 · {a.profile}")
    print(totals(a))
    for message in result["warnings"]:
        print(message, file=sys.stderr)
    print(dest / "全文核验与评委提问.md")
    return 3 if result["state"] == "failed" else 0


if __name__ == "__main__":
    sys.exit(main())
