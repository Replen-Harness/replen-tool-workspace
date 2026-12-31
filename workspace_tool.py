"""Workspace management REPL-Tool.

The tool mirrors the workspace registry contract in `replen-workspace`:
`.replen/projects.toml` plus optional fragments under
`.replen/projects/*.toml`. Every mutation validates the complete prospective
registry before an atomic write, and never touches project source files.
"""

from __future__ import annotations

import json
import os
import re
import tomllib
from pathlib import Path
from typing import Any, NoReturn

MARKER = ".replen"
MANIFEST = "projects.toml"
FRAGMENTS = "projects"
VAULT = "vault"
VAULT_FOLDERS = ("public", "internal", "_meta")
ID_PATTERN = re.compile(r"^[a-z][a-z0-9_-]*$")
LANGUAGE_PATTERN = re.compile(r"^[A-Za-z0-9+#_-]+$")
PROJECT_FIELDS = {
    "id",
    "name",
    "root",
    "languages",
    "ignore",
    "build",
    "default_branch",
    "parent",
    "depends_on",
}
_UNSET = object()


def _fail(message: str) -> NoReturn:
    """Raise one typed validation error."""
    raise ValueError(message)


def _root() -> Path:
    """Return the canonical workspace root."""
    return Path.cwd().resolve()


def _marker() -> Path:
    """Return the marker directory path."""
    return _root() / MARKER


def _manifest_path() -> Path:
    """Return the inline manifest path."""
    return _marker() / MANIFEST


def _fragments_path() -> Path:
    """Return the fragments directory path."""
    return _marker() / FRAGMENTS


def _relative(path: Path) -> str:
    """Render a path relative to the workspace root when possible."""
    try:
        return path.relative_to(_root()).as_posix()
    except ValueError:
        return path.as_posix()


def _fail_at(path: Path, message: str) -> NoReturn:
    """Raise one refusal naming its file."""
    _fail(f"schema.invalid: {_relative(path)}: {message}")


def _string_list(value: object, field: str, path: Path) -> list[str]:
    """Validate a list of non-empty strings."""
    if value is None:
        return []
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        _fail_at(path, f"project field `{field}` must be a list of strings")
    out: list[str] = []
    for item in value:
        text = item.strip()
        if not text:
            _fail_at(path, f"project field `{field}` contains an empty value")
        if text not in out:
            out.append(text)
    return out


def _validate_id(value: object, path: Path, field: str = "id") -> str:
    """Validate a project id slug."""
    if not isinstance(value, str) or not value:
        _fail_at(path, f"project field `{field}` must be a non-empty string")
    if len(value) > 64 or not ID_PATTERN.fullmatch(value) or value[-1] in "-_":
        _fail_at(
            path,
            f"project id `{value}` is not a slug: starts with a lowercase letter, "
            "uses lowercase letters, digits, '-' and '_', and ends with a letter or digit",
        )
    return value


def _validate_languages(value: object, path: Path) -> list[str]:
    """Validate and canonicalise the languages list."""
    if not isinstance(value, list) or not value:
        _fail_at(path, "project field `languages` must declare at least one language")
    out: set[str] = set()
    for raw in value:
        if not isinstance(raw, str) or not raw.strip():
            _fail_at(path, "project field `languages` contains an invalid name")
        text = raw.strip()
        if not LANGUAGE_PATTERN.fullmatch(text):
            _fail_at(path, f"language `{text}` is not a valid language name")
        out.add(text.lower())
    return sorted(out)


def _parse_file(path: Path) -> tuple[Path, dict[str, Any]]:
    """Parse one TOML file."""
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as error:
        _fail_at(path, f"cannot read: {error}")
    try:
        table = tomllib.loads(text)
    except tomllib.TOMLDecodeError as error:
        _fail_at(path, f"is not valid TOML: {error}")
    return path, table


def _entry(path: Path, raw: object) -> dict[str, Any]:
    """Validate one raw project entry."""
    if not isinstance(raw, dict):
        _fail_at(path, "a project entry must be a table")
    unknown = set(raw) - PROJECT_FIELDS
    if unknown:
        _fail_at(path, f"unknown key `{sorted(unknown)[0]}`")
    project_id = _validate_id(raw.get("id"), path)
    name = raw.get("name")
    if not isinstance(name, str) or not name.strip():
        _fail_at(path, f"project `{project_id}` field `name` must be non-empty")
    root_text = raw.get("root")
    if not isinstance(root_text, str) or not root_text.strip():
        _fail_at(path, f"project `{project_id}` field `root` must be non-empty")
    languages = _validate_languages(raw.get("languages"), path)
    ignore = _string_list(raw.get("ignore"), "ignore", path)
    build = _string_list(raw.get("build"), "build", path)
    default_branch = raw.get("default_branch")
    if default_branch is not None:
        if (
            not isinstance(default_branch, str)
            or not default_branch.strip()
            or any(ch.isspace() for ch in default_branch)
        ):
            _fail_at(path, f"project `{project_id}` has an invalid default_branch")
        default_branch = default_branch.strip()
    parent = raw.get("parent")
    if parent is not None:
        parent = _validate_id(parent, path, "parent")
    depends_raw = raw.get("depends_on", [])
    if not isinstance(depends_raw, list):
        _fail_at(path, f"project `{project_id}` field `depends_on` must be a list")
    depends: list[str] = []
    for item in depends_raw:
        if not isinstance(item, str):
            _fail_at(
                path, f"project `{project_id}` depends_on entries must be project ids"
            )
        dep = _validate_id(item, path, "depends_on")
        if dep not in depends:
            depends.append(dep)
    declared_root = root_text.strip()
    resolved = (_root() / declared_root).resolve()
    workspace = _root()
    if resolved != workspace and workspace not in resolved.parents:
        _fail_at(
            path,
            f"project `{project_id}` root `{declared_root}` is outside the workspace",
        )
    if not resolved.exists():
        _fail_at(path, f"project `{project_id}` root `{declared_root}` does not exist")
    if not resolved.is_dir():
        _fail_at(
            path, f"project `{project_id}` root `{declared_root}` is not a directory"
        )
    return {
        "id": project_id,
        "name": name.strip(),
        "root": declared_root,
        "root_path": resolved,
        "languages": languages,
        "ignore": ignore,
        "build": build,
        "default_branch": default_branch,
        "parent": parent,
        "depends_on": depends,
        "source": path,
    }


def _read_manifest_parts() -> tuple[Path, str | None, list[tuple[Path, str]]]:
    """Read the inline manifest and fragment texts without validating."""
    manifest = _manifest_path()
    inline = manifest.read_text(encoding="utf-8") if manifest.is_file() else None
    fragments: list[tuple[Path, str]] = []
    fragment_dir = _fragments_path()
    if fragment_dir.is_dir():
        for path in sorted(fragment_dir.glob("*.toml"), key=lambda item: item.name):
            if path.is_file():
                fragments.append((path, path.read_text(encoding="utf-8")))
    return manifest, inline, fragments


def _raw_entries(
    manifest: Path, inline: str | None, fragments: list[tuple[Path, str]]
) -> list[tuple[Path, dict[str, Any]]]:
    """Parse declarations into (source, raw-entry) pairs."""
    entries: list[tuple[Path, dict[str, Any]]] = []
    if inline is None:
        if not fragments:
            _fail_at(
                manifest, "workspace declares no projects; add [[project]] entries"
            )
    else:
        try:
            table = tomllib.loads(inline)
        except tomllib.TOMLDecodeError as error:
            _fail_at(manifest, f"is not valid TOML: {error}")
        unknown = set(table) - {"version", "project"}
        if unknown:
            _fail_at(
                manifest,
                f"unknown key `{sorted(unknown)[0]}`; this file declares projects and nothing else",
            )
        if table.get("version") != "1.0":
            _fail_at(manifest, 'version is required and must be "1.0"')
        projects = table.get("project", [])
        if not isinstance(projects, list):
            _fail_at(manifest, "project must be an array of tables")
        for index, raw in enumerate(projects):
            if not isinstance(raw, dict):
                _fail_at(manifest, f"project entry {index + 1} must be a table")
            entries.append((manifest, raw))
    for path, text in fragments:
        try:
            raw = tomllib.loads(text)
        except tomllib.TOMLDecodeError as error:
            _fail_at(path, f"is not valid TOML: {error}")
        if not isinstance(raw, dict):
            _fail_at(path, "a project fragment must be a table")
        entries.append((path, raw))
    if not entries:
        _fail_at(manifest, "workspace declares no projects; add [[project]] entries")
    return entries


def _validate_entries(
    entries: list[tuple[Path, dict[str, Any]]],
) -> list[dict[str, Any]]:
    """Compile and validate every project declaration."""
    projects: list[dict[str, Any]] = []
    seen_ids: dict[str, Path] = {}
    seen_roots: dict[Path, str] = {}
    for source, raw in entries:
        project = _entry(source, raw)
        project_id = project["id"]
        if project_id in seen_ids:
            _fail_at(source, f"project id `{project_id}` is declared twice")
        root_path = Path(str(project["root_path"]))
        if root_path in seen_roots:
            _fail_at(
                source,
                f"projects `{seen_roots[root_path]}` and `{project_id}` share root "
                f"`{project['root']}`",
            )
        seen_ids[project_id] = source
        seen_roots[root_path] = project_id
        projects.append(project)
    by_id = {project["id"]: project for project in projects}
    for project in projects:
        project_id = project["id"]
        source = project["source"]
        parent = project["parent"]
        if parent is not None:
            if parent == project_id:
                _fail_at(source, f"project `{project_id}` cannot be its own parent")
            if parent not in by_id:
                _fail_at(
                    source, f"project `{project_id}` names unknown parent `{parent}`"
                )
            if not (
                project["root_path"] != by_id[parent]["root_path"]
                and by_id[parent]["root_path"] in project["root_path"].parents
            ):
                _fail_at(
                    source,
                    f"project `{project_id}` root is not inside parent `{parent}` root",
                )
        enclosing = [
            other
            for other in projects
            if other["id"] != project_id
            and other["root_path"] != project["root_path"]
            and other["root_path"] in project["root_path"].parents
        ]
        nearest = max(
            enclosing, key=lambda item: len(item["root_path"].parts), default=None
        )
        if nearest is None:
            if parent is not None:
                _fail_at(
                    source,
                    f"project `{project_id}` names parent `{parent}`, which does not contain it",
                )
        elif parent is None:
            _fail_at(
                source,
                f"project `{project_id}` is nested inside `{nearest['id']}` without a parent",
            )
        elif parent != nearest["id"]:
            _fail_at(
                source,
                f"project `{project_id}` parent must be nearest enclosing project "
                f"`{nearest['id']}`",
            )
        for dep in project["depends_on"]:
            if dep == project_id:
                _fail_at(source, f"project `{project_id}` cannot depend on itself")
            if dep not in by_id:
                _fail_at(
                    source, f"project `{project_id}` depends on unknown project `{dep}`"
                )
    visiting: set[str] = set()
    visited: set[str] = set()

    def visit(project_id: str) -> None:
        if project_id in visiting:
            _fail(f"dependency cycle includes project `{project_id}`")
        if project_id in visited:
            return
        visiting.add(project_id)
        for dep in by_id[project_id]["depends_on"]:
            visit(dep)
        visiting.remove(project_id)
        visited.add(project_id)

    for project_id in by_id:
        visit(project_id)
    return projects


def _load_registry() -> list[dict[str, Any]]:
    """Load and validate the current registry."""
    manifest, inline, fragments = _read_manifest_parts()
    return _validate_entries(_raw_entries(manifest, inline, fragments))


def _public(project: dict[str, Any]) -> dict[str, Any]:
    """Return a JSON-compatible project record."""
    return {
        "id": project["id"],
        "name": project["name"],
        "root": project["root"],
        "root_path": str(project["root_path"]),
        "languages": project["languages"],
        "ignore": project["ignore"],
        "build": project["build"],
        "default_branch": project["default_branch"],
        "parent": project["parent"],
        "depends_on": project["depends_on"],
        "source": _relative(project["source"]),
    }


def _toml_value(value: object) -> str:
    """Render one TOML value deterministically."""
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, list):
        return "[" + ", ".join(_toml_value(item) for item in value) + "]"
    _fail(f"cannot render TOML value {value!r}")


def _render_fields(project: dict[str, Any], *, inline: bool) -> str:
    """Render one project table/block in canonical order."""
    lines: list[str] = []
    if inline:
        lines.append("[[project]]")
    fields: list[tuple[str, object]] = [
        ("id", project["id"]),
        ("name", project["name"]),
        ("root", project["root"]),
        ("languages", project["languages"]),
    ]
    if project["ignore"]:
        fields.append(("ignore", project["ignore"]))
    if project["build"]:
        fields.append(("build", project["build"]))
    if project["default_branch"] is not None:
        fields.append(("default_branch", project["default_branch"]))
    if project["parent"] is not None:
        fields.append(("parent", project["parent"]))
    if project["depends_on"]:
        fields.append(("depends_on", project["depends_on"]))
    for key, value in fields:
        lines.append(f"{key} = {_toml_value(value)}")
    return "\n".join(lines) + "\n"


def _render_fragment(project: dict[str, Any]) -> str:
    """Render one project fragment file."""
    return _render_fields(project, inline=False)


def _write_atomic(path: Path, text: str) -> None:
    """Write a file atomically in its own directory."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.tmp.{os.getpid()}")
    try:
        temporary.write_text(text, encoding="utf-8")
        os.replace(temporary, path)
    finally:
        if temporary.exists():
            temporary.unlink()


def _raw_from_project(project: dict[str, Any]) -> dict[str, Any]:
    """Build a raw declaration dict from a compiled project."""
    return {
        "id": project["id"],
        "name": project["name"],
        "root": project["root"],
        "languages": project["languages"],
        "ignore": project["ignore"],
        "build": project["build"],
        "default_branch": project["default_branch"],
        "parent": project["parent"],
        "depends_on": project["depends_on"],
    }


def _prospective_entries(
    projects: list[dict[str, Any]],
    replacement: dict[str, Any] | None,
    removed: str | None,
) -> list[tuple[Path, dict[str, Any]]]:
    """Build a prospective registry entry list."""
    entries: list[tuple[Path, dict[str, Any]]] = []
    for project in projects:
        if removed is not None and project["id"] == removed:
            continue
        if replacement is not None and project["id"] == replacement["id"]:
            entries.append((project["source"], _raw_from_project(replacement)))
        else:
            entries.append((project["source"], _raw_from_project(project)))
    if replacement is not None and not any(
        project["id"] == replacement["id"] for project in projects
    ):
        entries.append(
            (
                _fragments_path() / f"{replacement['id']}.toml",
                _raw_from_project(replacement),
            )
        )
    return entries


def _inline_blocks(text: str) -> list[tuple[int, int, str]]:
    """Return (start, end, project_id) line spans for inline [[project]] blocks."""
    lines = text.splitlines(keepends=True)
    starts = [
        index for index, line in enumerate(lines) if line.strip() == "[[project]]"
    ]
    spans: list[tuple[int, int, str]] = []
    for position, start in enumerate(starts):
        end = starts[position + 1] if position + 1 < len(starts) else len(lines)
        while end > start and (
            not lines[end - 1].strip() or lines[end - 1].lstrip().startswith("#")
        ):
            end -= 1
        block = "".join(lines[start:end])
        try:
            parsed = tomllib.loads(block)
        except tomllib.TOMLDecodeError as error:
            _fail_at(_manifest_path(), f"invalid project block: {error}")
        projects = parsed.get("project")
        if not isinstance(projects, list) or len(projects) != 1:
            _fail_at(_manifest_path(), "invalid [[project]] block")
        project_id = projects[0].get("id")
        if not isinstance(project_id, str):
            _fail_at(_manifest_path(), "project block has no id")
        spans.append((start, end, project_id))
    return spans


def _rewrite_inline(text: str, project_id: str, replacement: str | None) -> str:
    """Replace or remove one inline [[project]] block, keeping all other text."""
    lines = text.splitlines(keepends=True)
    spans = _inline_blocks(text)
    for start, end, found_id in spans:
        if found_id != project_id:
            continue
        before = "".join(lines[:start])
        after = "".join(lines[end:])
        if replacement is None:
            merged = (
                before.rstrip()
                + ("\n\n" if before.strip() and after.strip() else "\n")
                + after.lstrip()
            )
            return merged if merged.endswith("\n") else merged + "\n"
        block = replacement if replacement.endswith("\n") else replacement + "\n"
        if before and not before.endswith("\n\n"):
            before = before.rstrip() + "\n\n"
        if after and not after.startswith("\n"):
            block += "\n"
        return before + block + after
    _fail_at(_manifest_path(), f"project `{project_id}` is not declared inline")


def info() -> dict[str, Any]:
    """Report workspace root, marker, vault layout and registry summary."""
    root = _root()
    marker = _marker()
    vault = marker / VAULT
    try:
        projects = _load_registry()
        registry_valid = True
        project_count: int | None = len(projects)
        error: str | None = None
    except ValueError as failure:
        registry_valid = False
        project_count = None
        error = str(failure)
    return {
        "root": str(root),
        "marker": {"path": _relative(marker), "exists": marker.is_dir()},
        "vault": {
            "path": _relative(vault),
            "folders": {name: (vault / name).is_dir() for name in VAULT_FOLDERS},
        },
        "registry": {
            "path": _relative(_manifest_path()),
            "exists": _manifest_path().is_file(),
            "fragments": _relative(_fragments_path()),
            "valid": registry_valid,
            "project_count": project_count,
            "error": error,
        },
    }


def validate() -> dict[str, Any]:
    """Validate the project registry and return structured errors and projects."""
    try:
        projects = _load_registry()
    except ValueError as failure:
        return {"valid": False, "errors": [{"message": str(failure)}], "projects": []}
    return {
        "valid": True,
        "errors": [],
        "projects": [_public(project) for project in projects],
    }


def list_projects() -> dict[str, Any]:
    """List validated projects declared in the workspace registry."""
    projects = _load_registry()
    return {
        "root": str(_root()),
        "projects": [_public(project) for project in projects],
    }


def show_project(project_id: str) -> dict[str, Any]:
    """Show one project with resolved root, source file and dependencies."""
    for project in _load_registry():
        if project["id"] == project_id:
            return _public(project)
    _fail(f"unknown project `{project_id}`")


def resolve_path(path: str = ".") -> dict[str, Any]:
    """Resolve a workspace-relative path and attribute it to its deepest project."""
    if not isinstance(path, str) or "\x00" in path:
        _fail("path must be a string without NUL")
    root = _root()
    candidate = (root / path).resolve(strict=False)
    if candidate != root and root not in candidate.parents:
        _fail(f"path `{path}` is outside the workspace")
    projects = _load_registry()
    matches = [
        project
        for project in projects
        if candidate == project["root_path"]
        or project["root_path"] in candidate.parents
    ]
    owner = max(matches, key=lambda item: len(item["root_path"].parts), default=None)
    return {
        "path": path,
        "absolute": str(candidate),
        "workspace_relative": _relative(candidate),
        "exists": candidate.exists(),
        "project": None if owner is None else owner["id"],
        "project_root": None if owner is None else _relative(owner["root_path"]),
    }


LANGUAGE_BY_SUFFIX = {
    ".rs": "rust",
    ".py": "python",
    ".pyi": "python",
    ".ts": "typescript",
    ".tsx": "typescript",
    ".mts": "typescript",
    ".cts": "typescript",
    ".js": "javascript",
    ".jsx": "javascript",
    ".mjs": "javascript",
    ".cjs": "javascript",
    ".go": "go",
    ".c": "c",
    ".h": "c",
    ".cc": "cpp",
    ".cpp": "cpp",
    ".hpp": "cpp",
    ".sh": "shell",
    ".bash": "shell",
    ".md": "markdown",
    ".toml": "toml",
    ".json": "json",
    ".yaml": "yaml",
    ".yml": "yaml",
}
SEED_SKIP_DIRS = {
    ".git",
    ".replen",
    "target",
    "node_modules",
    ".venv",
    "venv",
    "dist",
    "build",
    "worktrees",
    "__pycache__",
}


def _project_id(name: str) -> str:
    """Derive a valid project id from a directory name."""
    slug = ""
    for char in name:
        if char.isascii() and char.isalnum():
            slug += char.lower()
        elif slug and not slug.endswith("-"):
            slug += "-"
    slug = slug.rstrip("-_")
    if not slug or not ("a" <= slug[0] <= "z"):
        slug = f"project-{slug}" if slug else "workspace"
    slug = slug[:64].rstrip("-_")
    if not ID_PATTERN.fullmatch(slug) or slug[-1] in "-_":
        return "workspace"
    return slug


def _detect_languages(root: Path) -> list[str]:
    """Detect languages present under the workspace root."""
    languages: set[str] = set()
    visited = 0
    for _dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in SEED_SKIP_DIRS)
        for filename in filenames:
            visited += 1
            if visited > 20_000:
                break
            language = LANGUAGE_BY_SUFFIX.get(Path(filename).suffix.lower())
            if language is not None:
                languages.add(language)
        if visited > 20_000:
            break
    return sorted(languages)


def _seed_registry(root: Path) -> bool:
    """Seed a valid root project when no registry exists yet."""
    marker = root / MARKER
    manifest = marker / MANIFEST
    if manifest.exists():
        return False
    fragments = marker / FRAGMENTS
    has_fragments = fragments.is_dir() and any(
        path.is_file() for path in fragments.glob("*.toml")
    )
    if has_fragments:
        text = 'version = "1.0"\n'
        _write_atomic(manifest, text)
        try:
            _load_registry()
        except ValueError:
            manifest.unlink(missing_ok=True)
            raise
        return True
    languages = _detect_languages(root) or ["text"]
    name = root.name or "workspace"
    project_id = _project_id(name)
    raw: dict[str, Any] = {
        "id": project_id,
        "name": name,
        "root": ".",
        "languages": languages,
    }
    compiled = _validate_entries([(manifest, raw)])
    body = _render_fields(compiled[0], inline=True)
    _write_atomic(manifest, 'version = "1.0"\n\n' + body)
    return True


def init() -> dict[str, Any]:
    """Create or repair the .replen marker, vault folders and project registry."""
    root = _root()
    marker = _marker()
    if marker.exists() and not marker.is_dir():
        _fail(f"{_relative(marker)} exists and is not a directory")
    resolved_marker = marker.resolve(strict=False)
    if resolved_marker != root and root not in resolved_marker.parents:
        _fail(f"{_relative(marker)} resolves outside the workspace")
    created: list[str] = []
    existing: list[str] = []
    targets = [
        marker,
        marker / VAULT,
        *(marker / VAULT / name for name in VAULT_FOLDERS),
    ]
    for target in targets:
        if target.is_dir():
            existing.append(_relative(target))
        else:
            target.mkdir(parents=True, exist_ok=True)
            created.append(_relative(target))
    registry_seeded = _seed_registry(root)
    if registry_seeded:
        created.append(_relative(_manifest_path()))
    return {
        "root": str(root),
        "created": created,
        "existing": existing,
        "registry_seeded": registry_seeded,
    }


def add_project(
    project_id: str,
    name: str,
    root: str,
    languages: list[str],
    ignore: list[str] | None = None,
    build: list[str] | None = None,
    default_branch: str | None = None,
    parent: str | None = None,
    depends_on: list[str] | None = None,
) -> dict[str, Any]:
    """Validate and add a project as a registry fragment."""
    manifest, inline, fragments = _read_manifest_parts()
    fragment_path = _fragments_path() / f"{project_id}.toml"
    if fragment_path.exists() or any(path == fragment_path for path, _ in fragments):
        _fail(f"fragment `{_relative(fragment_path)}` already exists")
    raw: dict[str, Any] = {
        "id": project_id,
        "name": name,
        "root": root,
        "languages": languages,
        "ignore": ignore or [],
        "build": build or [],
        "default_branch": default_branch,
        "parent": parent,
        "depends_on": depends_on or [],
    }
    existing_entries: list[tuple[Path, dict[str, Any]]] = []
    manifest_existed = inline is not None
    if inline is None:
        inline = 'version = "1.0"\n'
    if manifest_existed or fragments:
        existing_entries = _raw_entries(manifest, inline, fragments)
    candidate_entries = [*existing_entries, (fragment_path, raw)]
    compiled = _validate_entries(candidate_entries)
    if not manifest_existed:
        _write_atomic(manifest, inline)
    _write_atomic(
        fragment_path,
        _render_fragment(next(p for p in compiled if p["id"] == project_id)),
    )
    return _public(next(project for project in compiled if project["id"] == project_id))


def update_project(
    project_id: str,
    *,
    name: object = _UNSET,
    root: object = _UNSET,
    languages: object = _UNSET,
    ignore: object = _UNSET,
    build: object = _UNSET,
    default_branch: object = _UNSET,
    parent: object = _UNSET,
    depends_on: object = _UNSET,
) -> dict[str, Any]:
    """Update a project declaration with full prospective validation."""
    changes = {
        "name": name,
        "root": root,
        "languages": languages,
        "ignore": ignore,
        "build": build,
        "default_branch": default_branch,
        "parent": parent,
        "depends_on": depends_on,
    }
    if all(value is _UNSET for value in changes.values()):
        _fail("update_project needs at least one field to change")
    projects = _load_registry()
    current = next(
        (project for project in projects if project["id"] == project_id), None
    )
    if current is None:
        _fail(f"unknown project `{project_id}`")
    raw = _raw_from_project(current)
    for key, value in changes.items():
        if value is not _UNSET:
            raw[key] = value
    replacement = _entry(current["source"], raw)
    replacement["source"] = current["source"]
    compiled = _validate_entries(_prospective_entries(projects, replacement, None))
    updated = next(project for project in compiled if project["id"] == project_id)
    if current["source"] == _manifest_path():
        text = _manifest_path().read_text(encoding="utf-8")
        _write_atomic(
            _manifest_path(),
            _rewrite_inline(text, project_id, _render_fields(updated, inline=True)),
        )
    else:
        _write_atomic(current["source"], _render_fragment(updated))
    return _public(updated)


def remove_project(project_id: str) -> dict[str, Any]:
    """Remove a project declaration without deleting project files."""
    projects = _load_registry()
    current = next(
        (project for project in projects if project["id"] == project_id), None
    )
    if current is None:
        _fail(f"unknown project `{project_id}`")
    remaining = [project for project in projects if project["id"] != project_id]
    if not remaining:
        _fail(
            "cannot remove the last project: a workspace must declare at least one project"
        )
    _validate_entries(_prospective_entries(projects, None, project_id))
    if current["source"] == _manifest_path():
        text = _manifest_path().read_text(encoding="utf-8")
        _write_atomic(_manifest_path(), _rewrite_inline(text, project_id, None))
    else:
        current["source"].unlink()
    return {"removed": project_id, "source": _relative(current["source"])}
