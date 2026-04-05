from __future__ import annotations

from pathlib import Path

from pydantic import BaseModel, Field

from companion.config import Settings
from companion.tools.safety import canonicalize_allowed_path


class ListAllowedRootsInput(BaseModel):
    pass


class ListDirectoryInput(BaseModel):
    path: str


class StatPathInput(BaseModel):
    path: str


class ReadTextFileInput(BaseModel):
    path: str
    start_line: int | None = None
    end_line: int | None = None
    max_chars: int | None = None


class SearchFilesByNameInput(BaseModel):
    query: str
    root: str | None = None


class SearchFileContentsInput(BaseModel):
    query: str
    root: str | None = None
    max_results: int = Field(default=20, ge=1, le=100)


class CheckForFileChangesInput(BaseModel):
    pass


class FilesystemTools:
    def __init__(self, settings: Settings, observation_service: object = None) -> None:
        self.settings = settings
        self.observation_service = observation_service

    def list_allowed_roots(self) -> list[str]:
        return [str(root) for root in self.settings.normalized_allowed_roots]

    def list_directory(self, path: str) -> list[dict[str, str | int | bool]]:
        resolved = canonicalize_allowed_path(path, self.settings)
        entries: list[dict[str, str | int | bool]] = []
        for child in sorted(resolved.iterdir(), key=lambda item: item.name.lower()):
            entries.append(
                {
                    "name": child.name,
                    "path": str(child),
                    "is_dir": child.is_dir(),
                    "size": child.stat().st_size,
                }
            )
        return entries

    def stat_path(self, path: str) -> dict[str, str | int | bool]:
        resolved = canonicalize_allowed_path(path, self.settings)
        stat_result = resolved.stat()
        return {
            "path": str(resolved),
            "is_dir": resolved.is_dir(),
            "size": stat_result.st_size,
            "modified_at": str(int(stat_result.st_mtime)),
        }

    def read_text_file(
        self,
        path: str,
        *,
        start_line: int | None = None,
        end_line: int | None = None,
        max_chars: int | None = None,
    ) -> str:
        resolved = canonicalize_allowed_path(path, self.settings)
        if resolved.is_dir():
            raise IsADirectoryError(f"{resolved} is a directory")

        text = resolved.read_text(encoding="utf-8", errors="ignore")
        lines = text.splitlines()
        start_index = max((start_line or 1) - 1, 0)
        end_index = end_line if end_line is not None else len(lines)
        sliced = "\n".join(lines[start_index:end_index])
        limit = max_chars or self.settings.max_file_read_chars
        return sliced[:limit]

    def search_files_by_name(self, query: str, root: str | None = None) -> list[str]:
        search_root = (
            canonicalize_allowed_path(root, self.settings)
            if root
            else self.settings.normalized_allowed_roots[0]
        )
        query_lower = query.lower()
        matches: list[str] = []
        for path in search_root.rglob("*"):
            if query_lower in path.name.lower():
                matches.append(str(path.resolve()))
            if len(matches) >= 50:
                break
        return matches

    def search_file_contents(
        self,
        query: str,
        *,
        root: str | None = None,
        max_results: int = 20,
    ) -> list[dict[str, str]]:
        search_root = (
            canonicalize_allowed_path(root, self.settings)
            if root
            else self.settings.normalized_allowed_roots[0]
        )
        query_lower = query.lower()
        results: list[dict[str, str]] = []
        for path in search_root.rglob("*"):
            if path.is_dir() or path.name.startswith(".") or path.is_symlink():
                continue
            try:
                text = path.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue
            if query_lower in text.lower():
                results.append(
                    {
                        "path": str(path.resolve()),
                        "snippet": text[: min(len(text), 240)],
                    }
                )
            if len(results) >= max_results:
                break
        return results

    async def check_for_file_changes(self) -> dict[str, int]:
        """Scan allowed roots for changed files and return a summary."""
        if not self.observation_service:
            return {"error": "Observation service not available"}
        # scan_allowed_roots is now a method on the injected service
        return await self.observation_service.scan_allowed_roots()
