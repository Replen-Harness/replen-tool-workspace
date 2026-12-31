#!/usr/bin/env python3
"""Verify CI workflow structure, gate inventory, labels and versions policy."""

from __future__ import annotations

import pathlib
import re
import subprocess
import sys
import tomllib

ROOT = pathlib.Path(__file__).resolve().parents[2]
SHA = re.compile(r"^[0-9a-f]{40}$")
JOB_RE = re.compile(r"^  ([a-z][a-z0-9-]*):\s*$", re.MULTILINE)


def check_workflow(path: pathlib.Path) -> list[str]:
    """Return every policy violation in one workflow file."""
    text = path.read_text(encoding="utf-8")
    problems: list[str] = []
    if "pull_request_target" in text:
        problems.append(f"{path.name}: pull_request_target is forbidden")
    if "continue-on-error: true" in text:
        problems.append(f"{path.name}: continue-on-error is forbidden")
    if "write-all" in text:
        problems.append(f"{path.name}: write-all permission is forbidden")
    if "permissions:" not in text:
        problems.append(f"{path.name}: top-level permissions required")
    if "timeout-minutes:" not in text:
        problems.append(f"{path.name}: jobs need timeout-minutes")
    for use in re.findall(r"uses:\s*([^\s#]+)", text):
        if use.startswith("./"):
            continue
        if "@" not in use or not SHA.match(use.rsplit("@", 1)[1]):
            problems.append(f"{path.name}: action not pinned to 40-char SHA: {use}")
    for match in re.finditer(r"^\s*timeout-minutes:\s*(\d+)\s*$", text, re.MULTILINE):
        if int(match.group(1)) <= 0 or int(match.group(1)) > 120:
            problems.append(f"{path.name}: timeout out of 1..120 minutes")
    if path.name == "ci.yml":
        if "ci-required:" not in text:
            problems.append(f"{path.name}: missing ci-required aggregate job")
        if "if: always()" not in text:
            problems.append(f"{path.name}: ci-required must use if: always()")
        for trigger in ("pull_request:", "merge_group:", "push:"):
            if trigger not in text:
                problems.append(f"{path.name}: missing trigger {trigger}")
        if "paths:" in text or "paths-ignore:" in text:
            problems.append(f"{path.name}: path filters are forbidden on required CI")
    if path.name == "release.yml" and "environment: release" not in text:
        problems.append(
            f"{path.name}: release job must use the protected release environment"
        )
    return problems


def check_groups(root: pathlib.Path) -> list[str]:
    """Verify groups.toml maps every CI job to an existing local command."""
    problems: list[str] = []
    workflow_path = root / ".github/workflows/ci.yml"
    groups_path = root / "scripts/gates/groups.toml"
    if not groups_path.is_file():
        return ["scripts/gates/groups.toml missing"]
    if not workflow_path.is_file():
        return [".github/workflows/ci.yml missing"]
    data = tomllib.loads(groups_path.read_text(encoding="utf-8"))
    workflow = workflow_path.read_text(encoding="utf-8")
    if data.get("required_check") != "ci-required":
        problems.append("groups.toml required_check must be ci-required")
    jobs = data.get("job", [])
    if not jobs:
        return problems + ["groups.toml has no job entries"]
    names = [job["name"] for job in jobs]
    if len(names) != len(set(names)):
        problems.append("groups.toml has duplicate job names")
    job_names = set(JOB_RE.findall(workflow))
    for job in jobs:
        name = job["name"]
        command = job["command"]
        if name not in job_names:
            problems.append(f"workflow missing job {name}")
        if command not in workflow:
            problems.append(
                f"workflow does not run the declared command for {name}: {command}"
            )
        for token in re.findall(r"(?:[A-Za-z0-9_./-]+\.(?:py|sh))", command):
            if not (root / token).is_file():
                problems.append(f"groups.toml {name} names missing script {token}")
    needs = re.search(r"ci-required:.*?needs:\s*\[([^\]]+)\]", workflow, re.DOTALL)
    if needs is None:
        problems.append("ci-required needs list not found")
    else:
        listed = {item.strip() for item in needs.group(1).split(",") if item.strip()}
        missing = set(names) - listed
        if missing:
            problems.append(f"ci-required needs missing jobs: {sorted(missing)}")
    return problems


def check_labels(root: pathlib.Path) -> list[str]:
    """Validate labels-as-code and CODEOWNERS basics."""
    problems: list[str] = []
    labels = root / ".github/labels.yml"
    if not labels.is_file():
        return [".github/labels.yml missing"]
    text = labels.read_text(encoding="utf-8")
    names = re.findall(r"^- name:\s*([^\s#]+)", text, re.MULTILINE)
    if not names:
        problems.append("labels.yml declares no labels")
    if len(names) != len(set(names)):
        problems.append("labels.yml has duplicate label names")
    for family in ("area/", "priority/", "status/", "size/"):
        if not any(label.startswith(family) for label in names):
            problems.append(f"labels.yml missing {family}* family")
    for kind in ("bug", "security", "dependencies", "breaking-change"):
        if kind not in names:
            problems.append(f"labels.yml missing {kind}")
    labeler = root / ".github/labeler.yml"
    if labeler.is_file():
        for label in re.findall(
            r"^\s*([a-z0-9-]+(?:/[a-z0-9-]+)?):\s*$",
            labeler.read_text(encoding="utf-8"),
            re.MULTILINE,
        ):
            if label in {"any", "all"}:
                continue
            if label not in names:
                problems.append(f"labeler.yml references undefined label {label}")
    owners = root / ".github/CODEOWNERS"
    if not owners.is_file() or "@" not in owners.read_text(encoding="utf-8"):
        problems.append("CODEOWNERS missing or has no owner")
    return problems


def check_versions(root: pathlib.Path) -> list[str]:
    """Validate umbrella submodule pins against versions.toml."""
    versions = root / "versions.toml"
    if not versions.is_file():
        return []
    problems: list[str] = []
    data = tomllib.loads(versions.read_text(encoding="utf-8"))
    for path, entry in data.get("components", {}).items():
        sub = root / path
        if not sub.is_dir():
            problems.append(f"submodule path missing: {path}")
            continue
        actual = subprocess.run(
            ["git", "-C", str(sub), "rev-parse", "HEAD"],
            capture_output=True,
            text=True,
            check=False,
        )
        if actual.returncode != 0:
            problems.append(f"submodule not initialized: {path}")
        elif actual.stdout.strip() != entry.get("commit"):
            problems.append(
                f"{path}: gitlink {actual.stdout.strip()} != versions.toml {entry.get('commit')}"
            )
        if (sub / ".gitmodules").exists():
            problems.append(f"{path}: nested .gitmodules forbidden")
        if entry.get("url", "").startswith(
            ("http://", "https://", "git@")
        ) and "@" in entry.get("url", ""):
            problems.append(f"{path}: credentials in submodule url forbidden")
    return problems


def check_repo(root: pathlib.Path) -> list[str]:
    """Return every configuration violation for one repository."""
    problems: list[str] = []
    workflows = sorted((root / ".github/workflows").glob("*.yml"))
    if not workflows:
        return ["no workflows found"]
    for workflow in workflows:
        problems.extend(check_workflow(workflow))
    problems.extend(check_groups(root))
    problems.extend(check_labels(root))
    problems.extend(check_versions(root))
    return problems


def main() -> int:
    """Run the CI configuration gate."""
    problems = check_repo(ROOT)
    if problems:
        for problem in problems:
            print(f"ci-config: {problem}", file=sys.stderr)
        return 1
    print("ci-config: workflows, gate inventory, labels and pins are clean")
    return 0


if __name__ == "__main__":
    sys.exit(main())
