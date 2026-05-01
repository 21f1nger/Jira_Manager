# UV on macOS (Apple Silicon M1–M4)

This project previously used a Windows `uv/uv.exe`. On macOS, use a native `uv` binary.

## Quick install (project-local)

```bash
# From project root
bash uv/install-uv-macos-m4.sh
# Result: uv binary will be at uv/uv (executable)
```

## Usage examples

```bash
# Sync dependencies
./uv/uv sync

# Run scripts
./uv/uv run pytest -q
./uv/uv run python -m src.main --help
```

## Alternative installs

- Homebrew: `brew install uv`
- Official installer: `curl -LsSf https://astral.sh/uv/install.sh | sh`

If installed globally, you can use `uv` directly (no need for the project-local wrapper).
