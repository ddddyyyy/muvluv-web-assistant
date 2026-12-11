#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
if [[ -x ./muvluv-assistant ]]; then
  exec ./muvluv-assistant browser "$@"
fi
if [[ ! -x .venv/bin/python ]]; then
  printf 'Python environment missing. Run: bash setup.sh\n' >&2
  exit 1
fi
exec .venv/bin/python -m muvluv_assistant browser "$@"
