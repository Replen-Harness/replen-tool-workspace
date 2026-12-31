#!/usr/bin/env python3
# SPDX-License-Identifier: MIT OR Apache-2.0
"""Custom required check: a PR into main must come from dev or a release branch."""

from __future__ import annotations

import os
import sys


def allowed(base: str, head: str) -> bool:
    """Whether base/head is the owner-controlled release path."""
    if base != "main":
        return True
    return head == "dev" or head.startswith(("release-plz-", "release/", "release-"))


def main() -> int:
    """Validate the current pull request refs from the environment."""
    event = os.environ.get("GITHUB_EVENT_NAME", "")
    if event and event != "pull_request":
        print(f"source-is-release: skipped non-PR event {event}")
        return 0
    base = os.environ.get("GITHUB_BASE_REF", "")
    head = os.environ.get("GITHUB_HEAD_REF", "")
    if not base or not head:
        print("source-is-release: base/head refs missing", file=sys.stderr)
        return 2
    if not allowed(base, head):
        print(
            f"source-is-release: PR into {base} must come from dev or release-*; got {head}",
            file=sys.stderr,
        )
        return 1
    print(f"source-is-release: {head} -> {base} allowed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
