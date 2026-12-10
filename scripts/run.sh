#!/usr/bin/env bash
# run.sh 建立 pythonsdk 的開發環境。library 沒有自己的設定目錄,
# setup 只建立 .venv 並安裝依賴; 可以隨時重跑。
set -euo pipefail
cd "$(dirname "$0")/.."

command -v uv >/dev/null || { echo "❌ 需要 uv: https://docs.astral.sh/uv/" >&2; exit 1; }
uv sync --frozen

echo
echo "接下來:"
echo "  pnpm test    # uv run pytest"
