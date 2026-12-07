#!/bin/sh
# One-line installer for Verifold (https://verifold.ai).
# Installs uv when missing, provisions Python >= 3.13 automatically, installs verifold-ai,
# wires the Verifold skill into local coding agents, and runs verifold doctor.
set -eu

export PATH="$HOME/.local/bin:$HOME/.cargo/bin:$PATH"

if ! command -v uv >/dev/null 2>&1; then
  printf '%s\n' "Installing uv..."
  curl -LsSf https://astral.sh/uv/install.sh | sh
  export PATH="$HOME/.local/bin:$HOME/.cargo/bin:$PATH"
fi

printf '%s\n' "Installing verifold-ai..."
uv tool install --upgrade --python ">=3.13" verifold-ai

VERIFOLD_BIN="$(command -v verifold || true)"
if [ -z "$VERIFOLD_BIN" ]; then
  BIN_DIR="$(uv tool dir --bin 2>/dev/null || printf '%s' "$HOME/.local/bin")"
  VERIFOLD_BIN="$BIN_DIR/verifold"
fi

if [ ! -x "$VERIFOLD_BIN" ]; then
  printf '%s\n' "error: could not locate installed verifold executable." >&2
  exit 1
fi

"$VERIFOLD_BIN" skill
printf '\n'
"$VERIFOLD_BIN" doctor || true
