from __future__ import annotations

import asyncio
import mimetypes
from pathlib import Path

from companion.config import Settings
from companion.memory.repository import Database
from companion.services.task_service import TaskService
from companion.utils.hashing import metadata_fingerprint

class ObservationService:
    _yield_every_files = 25

    def __init__(
        self,
        *,
        settings: Settings,
        database: Database,
        task_service: TaskService,
    ) -> None:
        self.settings = settings
        self.database = database
        self.task_service = task_service

    async def scan_allowed_roots(self) -> dict[str, int]:
        documents_seen = 0
        changed_files = 0
        tasks_created = 0
        files_since_yield = 0

        for root in self.settings.normalized_allowed_roots:
            if not root.exists() or not root.is_dir():
                continue
            for path in self._iter_observable_files(root):
                files_since_yield += 1
                if files_since_yield >= self._yield_every_files:
                    files_since_yield = 0
                    await asyncio.sleep(0)
                documents_seen += 1
                stat_result = path.stat()
                fingerprint = metadata_fingerprint(path)
                document_id, changed = await self.database.upsert_document(
                    doc_type="local_file",
                    canonical_ref=str(path),
                    title=path.name,
                    mime_type=mimetypes.guess_type(path.name)[0] or "text/plain",
                    hash_value=fingerprint,
                    metadata_json={
                        "path": str(path),
                        "extension": path.suffix.lower(),
                        "size": stat_result.st_size,
                        "modified_at_ns": stat_result.st_mtime_ns,
                    },
                )
                if not changed:
                    continue

                changed_files += 1
                await self.database.create_episode(
                    episode_type="file_change_detected",
                    summary=f"Detected change in {path.name}",
                    source_type="file",
                    source_ref=str(path),
                    salience_score=0.2,  # Lower salience, just a signal
                    confidence_score=1.0,
                    metadata_json={
                        "path": str(path),
                    },
                )
                # We no longer automatically queue followup tasks here.
                # Curiosity should decide if it wants to inspect.

        return {
            "documents_seen": documents_seen,
            "changed_files": changed_files,
            "tasks_created": tasks_created,
        }

    def _iter_observable_files(self, root: Path):
        db_file_path = self.settings.db_file_path
        data_dir = self.settings.data_dir.resolve()
        for path in root.rglob("*"):
            if not path.is_file():
                continue
            if any(part.startswith(".") for part in path.relative_to(root).parts):
                continue
            if path.is_symlink():
                continue
            resolved = path.resolve()
            if resolved == db_file_path:
                continue
            if resolved == data_dir or data_dir in resolved.parents:
                continue
            yield path
