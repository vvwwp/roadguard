"""Deterministic build provenance for auditable run manifests."""

from __future__ import annotations

import hashlib
import json
import subprocess
from pathlib import Path
from typing import Any

from roadguard import __version__

BUILD_IDENTITY_SCHEMA_VERSION = "roadguard-build/v1"
_BUILD_PATHS = ("src/roadguard", "migrations", "pyproject.toml", "uv.lock")


def _repository_root() -> Path:
    package_root = Path(__file__).resolve().parents[2]
    try:
        result = subprocess.run(
            ["git", "-C", str(package_root), "rev-parse", "--show-toplevel"],
            check=True,
            capture_output=True,
            text=True,
        )
    except (OSError, subprocess.CalledProcessError):
        return package_root
    return Path(result.stdout.strip()).resolve()


def _git(root: Path, *arguments: str) -> str | None:
    try:
        result = subprocess.run(
            ["git", "-C", str(root), *arguments],
            check=True,
            capture_output=True,
            text=True,
        )
    except (OSError, subprocess.CalledProcessError):
        return None
    return result.stdout.strip()


def _source_files(root: Path) -> list[Path]:
    files: list[Path] = []
    for relative in _BUILD_PATHS:
        path = root / relative
        if path.is_file():
            files.append(path)
        elif path.is_dir():
            files.extend(
                item
                for item in path.rglob("*")
                if item.is_file()
                and "__pycache__" not in item.parts
                and item.suffix not in {".pyc", ".pyo"}
            )
    if files:
        return sorted(set(files))
    package = Path(__file__).resolve().parent
    return sorted(item for item in package.rglob("*.py") if item.is_file())


def build_identity() -> dict[str, Any]:
    """Return source-derived provenance that is stable for an unchanged build."""
    root = _repository_root()
    files = _source_files(root)
    file_records = []
    for path in files:
        relative = path.relative_to(root).as_posix() if path.is_relative_to(root) else path.name
        file_records.append(
            {
                "path": relative,
                "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            }
        )
    commit = _git(root, "rev-parse", "HEAD")
    status = _git(root, "status", "--short", "--untracked-files=all", "--", *_BUILD_PATHS)
    dirty = None if status is None else bool(status)
    identity_payload = {
        "project_version": __version__,
        "git_commit": commit,
        "git_dirty": dirty,
        "files": file_records,
    }
    encoded = json.dumps(identity_payload, sort_keys=True, separators=(",", ":")).encode()
    return {
        "schema_version": BUILD_IDENTITY_SCHEMA_VERSION,
        "project_version": __version__,
        "git_commit": commit,
        "git_dirty": dirty,
        "identity_scope": list(_BUILD_PATHS),
        "build_identity_sha256": hashlib.sha256(encoded).hexdigest(),
    }
