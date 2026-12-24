"""The user's PhotoReady files: safe names, reading uploads, saving results, listing, deleting, 24-hour cleanup."""

import re
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import PurePosixPath

from constants import (
    FILE_LIFETIME_HOURS,
    MISSING_FILE_MESSAGE,
    NO_FILES_NOTE,
    RESULTS_PREFIX,
    UPLOAD_LINK_NEXT_STEP,
    UPLOADS_PREFIX,
)
from toolstore_client import StorageClient, StoredFile

# Only names this tool creates: one folder level, plain characters, no path tricks.
_SAFE_NAME = re.compile(rf"^({re.escape(UPLOADS_PREFIX)}|{re.escape(RESULTS_PREFIX)})[A-Za-z0-9][A-Za-z0-9._ ()-]{{0,119}}$")
_UNSAFE_STEM_CHARS = re.compile(r"[^A-Za-z0-9]+")
_FILE_LIFETIME = timedelta(hours=FILE_LIFETIME_HOURS)


def result_name(source_name: str, suffix: str, extension: str) -> str:
    """Readable result name from the source file, e.g. uploads/My Photo.HEIC -> results/My-Photo-600x600.jpg."""
    stem = _UNSAFE_STEM_CHARS.sub("-", PurePosixPath(source_name).stem).strip("-") or "file"
    return f"{RESULTS_PREFIX}{stem}-{suffix}.{extension}"


class FileStore:
    def __init__(self, storage: StorageClient, now: Callable[[], datetime] = lambda: datetime.now(UTC)) -> None:
        self._storage = storage
        self._now = now

    async def read(self, file_name: str) -> bytes:
        return await self._storage.download(_checked_name(file_name))

    async def save_result(self, file_name: str, data: bytes, content_type: str) -> dict:
        await self._remove_expired()
        name = _checked_name(file_name)
        await self._storage.upload(name, data, content_type)
        link = await self._storage.create_download_link(name)
        return {
            "file_name": file_name,
            "size_kb": to_kb(len(data)),
            "download_url": link["download_url"],
            "link_expires_at": link["expires_at"],
            "deleted_in_hours": FILE_LIFETIME_HOURS,
        }

    async def upload_link(self) -> dict:
        """A one-time link for the user to upload into their uploads/ folder, with what the AI should do next."""
        link = await self._storage.create_upload_link()
        return {
            "upload_url": link["upload_url"],
            "expires_at": link["expires_at"],
            "max_files": link["max_files"],
            "max_file_mb": link["max_file_mb"],
            "next_step": UPLOAD_LINK_NEXT_STEP,
        }

    async def list_files(self) -> dict:
        files = [self._describe(stored) for stored in await self._remove_expired()]
        return {"files": files, "note": NO_FILES_NOTE} if not files else {"files": files}

    async def delete(self, file_name: str | None = None, delete_all: bool = False) -> dict:
        if (file_name is None) == (not delete_all):
            raise ValueError("Give either one file_name to delete, or delete_all=true to delete every file.")
        wanted = None if delete_all else _checked_name(file_name)
        existing = [stored.name for stored in await self._storage.list_files()]
        if wanted is not None and wanted not in existing:
            raise FileNotFoundError(MISSING_FILE_MESSAGE.format(wanted))
        names = existing if wanted is None else [wanted]
        for name in names:
            await self._storage.delete(name)
        return {"deleted": names} if names else {"deleted": [], "note": NO_FILES_NOTE}

    async def _remove_expired(self) -> list[StoredFile]:
        """Delete files older than the file lifetime and return the ones that remain."""
        kept = []
        for stored in await self._storage.list_files():
            if self._now() - stored.created_at >= _FILE_LIFETIME:
                await self._storage.delete(stored.name)
            else:
                kept.append(stored)
        return kept

    def _describe(self, stored: StoredFile) -> dict:
        age = self._now() - stored.created_at
        return {
            "file_name": stored.name,
            "kind": "upload" if stored.name.startswith(UPLOADS_PREFIX) else "result",
            "size_kb": to_kb(stored.size_bytes),
            "age_minutes": int(age.total_seconds() // 60),
            "deleted_in_hours": int((_FILE_LIFETIME - age).total_seconds() // 3600),
        }


def _checked_name(file_name: str) -> str:
    if ".." in file_name or not _SAFE_NAME.match(file_name):
        raise ValueError(f"'{file_name}' is not one of your PhotoReady files. Use list_my_files to see the exact names.")
    return file_name


def to_kb(size_bytes: int) -> float:
    return round(size_bytes / 1024, 1)
