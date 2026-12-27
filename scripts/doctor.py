"""Offline setup diagnostics. Never opens user input documents."""

import argparse
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from local_model import LocalModel, choice, obj, readiness
from pdf_report import available

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--inference", action="store_true", help="核对权重并实际运行短文本生成")
    args = parser.parse_args()
    print("Python", sys.version.split()[0])
    missing = [name for name in ("pdftotext", "pdftoppm", "pdfinfo") if not shutil.which(name)]
    print("PDF 读取", "缺少 " + "、".join(missing) if missing else "就绪")
    print("PDF 导出", "支持直接下载" if available() else "使用浏览器打印")
    ready, message = readiness()
    print("模型", message)
    if args.inference:
        if not ready:
            sys.exit(2)
        model = LocalModel()
        result = model.ask(
            "请选择用于计算所给算式的运算。", "2 + 3", obj(operation=choice(["加法", "乘法"])), budget=50
        )
        if result["operation"] != "加法":
            raise SystemExit("本机推理结果不符合预期，请检查依赖。")
        print("本机权重与结构化输出检查通过。")
    if missing:
        raise SystemExit("请先安装 Poppler。")
