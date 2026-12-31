#!/usr/bin/env python3
# SPDX-License-Identifier: MIT OR Apache-2.0
"""Self-test for the source-is-release check."""

from __future__ import annotations

import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import source_is_release


def main() -> int:
    cases = [
        ("main", "dev", True),
        ("main", "release-plz-2026", True),
        ("main", "feature/x", False),
        ("dev", "feature/x", True),
    ]
    for base, head, expected in cases:
        if source_is_release.allowed(base, head) != expected:
            print(
                f"source-is-release self-test failed: {head}->{base}", file=sys.stderr
            )
            return 1
    print("source-is-release self-test ok")
    return 0


if __name__ == "__main__":
    sys.exit(main())
