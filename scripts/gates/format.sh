#!/usr/bin/env bash
# SPDX-License-Identifier: MIT OR Apache-2.0
# Formatting gate in check mode for every language this repository tracks.
#
# Exit codes: 0 formatted, 1 a file needs formatting, 2 a required tool is missing.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$ROOT"

require() {
    command -v "$1" >/dev/null 2>&1 || {
        echo "format: $1 missing" >&2
        exit 2
    }
}
status=0

if [ -f Cargo.toml ]; then
    require cargo
    cargo fmt --all -- --check || status=1
fi

# Shipped `.replen` layer files keep their hand layout because their parser
# enforces single-line lists; every other tracked TOML file is formatted.
if git ls-files -z '*.toml' ':(exclude).replen/**' | grep -zq .; then
    require taplo
    git ls-files -z '*.toml' ':(exclude).replen/**' | xargs -0 taplo fmt --check || status=1
fi

if git ls-files -z '*.sh' | grep -zq .; then
    require shfmt
    unformatted=$(git ls-files -z '*.sh' | xargs -0 shfmt -l || true)
    if [ -n "$unformatted" ]; then
        echo "format: shell scripts need shfmt: $unformatted" >&2
        status=1
    fi
fi

if git ls-files -z '*.go' | grep -zq .; then
    require gofmt
    unformatted=$(git ls-files -z '*.go' | xargs -0 gofmt -l || true)
    if [ -n "$unformatted" ]; then
        echo "format: Go files need gofmt: $unformatted" >&2
        status=1
    fi
fi

if git ls-files -z '*.py' | grep -zq .; then
    if command -v uvx >/dev/null 2>&1; then
        ruff_cmd=(uvx --from ruff==0.17.6 ruff)
    elif command -v ruff >/dev/null 2>&1; then
        ruff_cmd=(ruff)
    else
        echo "format: pinned ruff 0.17.6 required (install uv)" >&2
        exit 2
    fi
    ruff_version="$("${ruff_cmd[@]}" --version 2>/dev/null)" || {
        echo "format: cannot run ruff 0.17.6" >&2
        exit 2
    }
    if [ "$ruff_version" != "ruff 0.17.6" ]; then
        echo "format: expected ruff 0.17.6, got $ruff_version" >&2
        exit 2
    fi
    "${ruff_cmd[@]}" format --check . || status=1
fi

if git ls-files -z '*.js' '*.mjs' '*.cjs' '*.jsx' '*.ts' '*.tsx' '*.json' '*.json5' '*.md' '*.yml' '*.yaml' '*.css' '*.html' | grep -zq .; then
    require prettier
    if ! git ls-files -z '*.js' '*.mjs' '*.cjs' '*.jsx' '*.ts' '*.tsx' '*.json' '*.json5' '*.md' '*.yml' '*.yaml' '*.css' '*.html' | xargs -0 prettier --check --ignore-unknown; then
        status=1
    fi
fi

if [ "$status" -ne 0 ]; then
    echo "format: files need formatting" >&2
    exit 1
fi
echo "format: every tracked source and document is formatted"
