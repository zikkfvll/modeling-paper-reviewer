"""One disposable process per review. Communicates via files in its private directory."""

import json
import os
import re
import shutil
import subprocess
from pathlib import Path

from deep import analyze
from pdf_report import try_render
from report import data, markdown, verify_originals
from review import ROOT, audit_pdf


def write(path, value):
    tmp = path.with_suffix(".part")
    tmp.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


def page_count(path, limit):
    tool = shutil.which("pdfinfo")
    if not tool:
        raise ValueError("未找到 pdfinfo。请先安装 Poppler 后重启。")
    result = subprocess.run(
        [tool, str(path)], capture_output=True, timeout=25, env=dict(os.environ, LC_ALL="C")
    )
    m = re.search(rb"^Pages:\s+(\d+)", result.stdout, re.M)
    if result.returncode or not m:
        raise ValueError("无法读取 PDF。请检查文件是否损坏、加密或有访问限制。")
    if int(m[1]) > limit:
        label = "题面" if path.stem == "problem" else "论文"
        raise ValueError(f"网页每次最多处理 {limit} 页{label}。请拆分后重试。")


def run(root):
    def progress(percent, text, state="working"):
        write(root / "progress.json", {"state": state, "percent": percent, "text": text})

    try:
        meta = json.loads((root / "input.json").read_text(encoding="utf-8"))
        path = root / "paper.pdf"
        problem = root / "problem.pdf" if meta["problem"] else None
        progress(2, "检查 PDF 和物理页数")
        page_count(path, 60)
        if problem:
            page_count(problem, 20)
        progress(5, "建立页码索引，核验数值、单位与引用")
        a = audit_pdf(path, problem, enable_ocr=meta.get("ocr", True))
        a.doc.name = meta["paper"]
        if problem:
            a.question.name = meta["problem"]
        if meta["mode"] == "sample":
            d = json.loads((ROOT / "examples" / "review.json").read_text(encoding="utf-8"))
            if d["source"]["sha256"] != a.doc.sha or d["problem"]["sha256"] != a.question.sha:
                raise ValueError("示例已更新，需重新生成示例报告。")
            d["sample"] = True
        else:
            if meta["mode"] == "deep":
                initial = data(a)
                initial["state_label"] = "规则已完成，模型精读中"
                write(root / "early.json", initial)
            deep = analyze(a, meta["mode"], progress, root)
            d = data(a, deep)
        verify_originals(a)
        progress(98, "核实版本，生成审稿报告")
        (root / "report.md").write_text(markdown(d), encoding="utf-8")
        d["pdf_available"] = try_render(d, root / "report.pdf")
        write(root / "result.json", d)
        progress(100, d["state_label"], "done")
    except ValueError as exc:
        # Only developer-authored validation messages are safe to display.
        msg = str(exc)
        if not re.match(
            r"^(?:论文|题面|无法|未找到|请|PDF|示例|网页|核查期间|读入期间|文件头|未读到)", msg
        ):
            msg = "无法读取或分析当前 PDF。请确认文件能正常打开。"
        progress(0, msg, "error")
    except subprocess.TimeoutExpired:
        progress(0, "PDF 处理超时。请检查文件大小、扫描页或导出设置。", "error")
    except Exception:
        progress(0, "本机处理失败，请检查可用内存、Poppler 和模型安装。", "error")


if __name__ == "__main__":
    run(Path.cwd())
