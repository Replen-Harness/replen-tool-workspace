#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$ROOT"
export PYTHONDONTWRITEBYTECODE=1
export PYTHONHASHSEED=0
export PYTHONWARNINGS=error
sh scripts/gates/shell_lint.sh
bash scripts/gates/format.sh
command -v python3 >/dev/null || {
    echo "gates: python3 missing" >&2
    exit 2
}
RUFF_PIN="0.17.6"
TY_PIN="0.0.110"
if command -v uvx >/dev/null 2>&1; then
    RUFF=(uvx --from "ruff==${RUFF_PIN}" ruff)
    TY=(uvx --from "ty==${TY_PIN}" ty)
else
    if ! command -v ruff >/dev/null 2>&1 || ! command -v ty >/dev/null 2>&1; then
        echo "gates: pinned ruff ${RUFF_PIN} and ty ${TY_PIN} required (install uv)" >&2
        exit 2
    fi
    RUFF=(ruff)
    TY=(ty)
fi
ruff_version="$("${RUFF[@]}" --version 2>/dev/null)" || {
    echo "gates: cannot run ruff==${RUFF_PIN}" >&2
    exit 2
}
if [ "$ruff_version" != "ruff ${RUFF_PIN}" ]; then
    echo "gates: expected ruff ${RUFF_PIN}, got $ruff_version" >&2
    exit 2
fi
ty_version="$("${TY[@]}" --version 2>/dev/null)" || {
    echo "gates: cannot run ty==${TY_PIN}" >&2
    exit 2
}
case "$ty_version" in
"ty ${TY_PIN}"*) ;;
*)
    echo "gates: expected ty ${TY_PIN}, got $ty_version" >&2
    exit 2
    ;;
esac
"${RUFF[@]}" format --check .
"${RUFF[@]}" check --no-fix .
"${TY[@]}" check --error-on-warning .
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p 'test_*.py'
