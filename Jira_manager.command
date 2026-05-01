#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$ROOT_DIR"

if [[ ! -x "$ROOT_DIR/uv/uv" ]]; then
  echo "Project-local uv is not executable: $ROOT_DIR/uv/uv"
  echo "Run: chmod +x uv/uv"
  read -r -p "Press Enter to close..."
  exit 1
fi

"$ROOT_DIR/uv/uv" run jira-manager menu

echo
read -r -p "Press Enter to close..."
