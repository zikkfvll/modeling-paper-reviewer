#!/bin/zsh
# This launcher intentionally does not control browser tabs.
set -eu
cd "$(dirname "$0")"
export PATH="/opt/homebrew/bin:/usr/local/bin:$PATH"
for tool in pdftotext pdftoppm pdfinfo; do
  if ! command -v "$tool" >/dev/null; then
    print "缺少 Poppler。若已安装 Homebrew，可运行 brew install poppler"
    exit 1
  fi
done
python=python3
if [[ -x .venv/bin/python ]]; then
  python=.venv/bin/python
fi
exec "$python" -B src/server.py "$@"
