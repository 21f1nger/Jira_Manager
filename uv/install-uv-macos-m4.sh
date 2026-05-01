#!/usr/bin/env bash
# Install uv (astral) for macOS Apple Silicon (arm64/M1-M4) into project-local uv/ directory
# This script downloads the latest uv binary and places it into uv/uv (executable)
set -euo pipefail

TARGET_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
TARGET_FILE="${TARGET_DIR}/uv"

# Detect architecture (should be arm64)
ARCH="$(uname -m)"
OS="$(uname -s)"
if [[ "${OS}" != "Darwin" ]]; then
  echo "This installer is intended for macOS only."
  exit 1
fi

if [[ "${ARCH}" != "arm64" ]]; then
  echo "Warning: Detected architecture ${ARCH}. Trying to install x86_64 build via Rosetta..."
fi

# Try to download latest uv (arm64) from GitHub releases
# Stable URL pattern provided by astral:
# https://astral.sh/uv/install.sh (but we want local binary)

TMP_DIR="$(mktemp -d)"
trap 'rm -rf "${TMP_DIR}"' EXIT

# Use the official installer to get the binary into ~/.local/bin, then copy
/bin/bash -c "$(curl -fsSL https://astral.sh/uv/install.sh)" >/dev/null 2>&1 || true

# Try common locations
CANDIDATES=(
  "$HOME/.local/bin/uv"
  "$HOME/Library/Application Support/uv/uv"
  "/opt/homebrew/bin/uv"
  "/usr/local/bin/uv"
)

FOUND=""
for c in "${CANDIDATES[@]}"; do
  if [[ -x "$c" ]]; then
    FOUND="$c"
    break
  fi
done

if [[ -z "${FOUND}" ]]; then
  echo "Could not find uv after installation. Please install uv manually:"
  echo "  curl -LsSf https://astral.sh/uv/install.sh | sh"
  echo "or via Homebrew:"
  echo "  brew install uv"
  exit 1
fi

# Copy into project uv/uv (no extension on macOS)
cp -f "${FOUND}" "${TARGET_FILE}"
chmod +x "${TARGET_FILE}"

echo "uv installed to ${TARGET_FILE}"
