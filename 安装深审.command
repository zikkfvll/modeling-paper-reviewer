#!/bin/zsh
# Explicit, one-time setup. No paper is ever opened by this installer.
set -eu
cd "$(dirname "$0")"
export PATH="/opt/homebrew/bin:/usr/local/bin:$PATH"
if [[ "$(uname -s)" != Darwin || "$(uname -m)" != arm64 ]]; then
  print "视觉深审需要 Apple 芯片的 Mac。其他系统仍可使用快速核查。"
  exit 1
fi
if ! command -v python3.12 >/dev/null; then
  print "请先安装 Python 3.12。使用 Homebrew 时可运行 brew install python@3.12 poppler"
  exit 1
fi
if [[ ! -x .venv/bin/python ]]; then
  python3.12 -m venv .venv
fi
print "将下载约 3.06 GB 模型和所需依赖，仅保存在当前项目。模型可断点续传。"
.venv/bin/python -m pip install --disable-pip-version-check -r requirements-mlx.txt
.venv/bin/python -B scripts/fetch_model.py
.venv/bin/python -B scripts/doctor.py --inference
print "安装完成。请双击「启动审稿室.command」。"
