from __future__ import annotations

from pathlib import Path
import re

from companion.config import Settings


class PathSafetyError(ValueError):
    pass


def canonicalize_allowed_path(raw_path: str | Path, settings: Settings) -> Path:
    expanded = Path(raw_path).expanduser()
    for parent in (expanded, *expanded.parents):
        if parent.exists() and parent.is_symlink():
            raise PathSafetyError("Symlink targets are blocked")

    candidate = expanded.resolve()
    allowed_roots = settings.normalized_allowed_roots
    if not allowed_roots:
        raise PathSafetyError("No allowed roots are configured")

    for root in allowed_roots:
        try:
            candidate.relative_to(root)
        except ValueError:
            continue
        if any(part.startswith(".") for part in candidate.relative_to(root).parts):
            raise PathSafetyError("Hidden paths are blocked by default")
        return candidate
    raise PathSafetyError(f"Path '{candidate}' is outside the allowed roots")


def canonicalize_workspace_or_allowed_path(raw_path: str | Path, settings: Settings) -> Path:
    expanded = Path(raw_path).expanduser()
    for parent in (expanded, *expanded.parents):
        if parent.exists() and parent.is_symlink():
            raise PathSafetyError("Symlink targets are blocked")

    candidate = expanded.resolve()
    workspace_root = settings.project_root.resolve()
    if candidate == workspace_root or workspace_root in candidate.parents:
        return candidate
    return canonicalize_allowed_path(candidate, settings)
