"""Shared fixtures: env settings, a fake Tool Store storage, and in-memory test images (no binary files)."""

import io
import json
import math
import random
import sys
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import unquote

import httpx
import numpy as np
import pytest
from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from toolstore_client import StorageClient, UserIdentity

TOOLSTORE_HOST = "toolstore.test"
STORAGE_HOST = "storage.test"
NOW = datetime(2026, 12, 3, 12, 0, tzinfo=UTC)


@dataclass
class FakeFile:
    data: bytes
    content_type: str
    created_at: datetime


@dataclass
class FakeStorage:
    """In-memory stand-in for the Tool Store storage API and the signed storage URLs it hands out."""

    user_id: str = "user-1"
    files: dict[str, FakeFile] = field(default_factory=dict)
    status_override: int | None = None
    requests: list[httpx.Request] = field(default_factory=list)
    # Files are dated from this moment; tests that run the real server clock pass the real time.
    now: datetime = NOW

    def add(self, name: str, data: bytes, content_type: str = "image/jpeg", age_hours: float = 0) -> None:
        self.files[name] = FakeFile(data, content_type, self.now - timedelta(hours=age_hours))

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if request.url.host == STORAGE_HOST:
            return self._signed_url(request)
        if self.status_override:
            return httpx.Response(self.status_override)
        prefix = f"/dev_api/v1/tool-storage/{{}}/dev/photoready/{self.user_id}/"
        path = unquote(request.url.path)
        if request.method == "GET" and path == prefix.format("list").rstrip("/"):
            return httpx.Response(200, json={"files": [self._info(n) for n in self.files]})
        if request.method == "GET" and path.startswith(prefix.format("download")):
            name = path.removeprefix(prefix.format("download"))
            return httpx.Response(200, json=self._info(name)) if name in self.files else httpx.Response(404)
        if request.method == "DELETE" and path.startswith(prefix.format("delete")):
            self.files.pop(path.removeprefix(prefix.format("delete")), None)
            return httpx.Response(200, json={"success": True})
        if request.method == "POST" and path.endswith("/tool-storage/generate-upload-url"):
            body = json.loads(request.content)
            return httpx.Response(200, json={"upload_url": f"http://{STORAGE_HOST}/put/{body['file_name']}"})
        if request.method == "POST" and path == "/dev_api/v1/tool-download-links":
            body = json.loads(request.content)
            if body["file_name"] not in self.files:
                return httpx.Response(404)
            return httpx.Response(200, json={
                "download_url": f"https://api.test/v1/tool-download-links/code-{body['file_name']}",
                "expires_at": "2026-12-04T12:00:00Z",
            })
        if request.method == "POST" and path == "/dev_api/v1/tool-upload-links":
            return httpx.Response(200, json={
                "upload_url": "https://site.test/upload/link-token", "expires_at": "2026-12-03T12:15:00Z",
                "max_files": 10, "max_file_mb": 15,
            })
        return httpx.Response(404)

    def _signed_url(self, request: httpx.Request) -> httpx.Response:
        path = unquote(request.url.path)
        if request.method == "PUT":
            self.add(path.removeprefix("/put/"), request.content, request.headers["content-type"])
            return httpx.Response(200)
        stored = self.files.get(path.removeprefix("/get/"))
        return httpx.Response(200, content=stored.data) if stored else httpx.Response(404)

    def _info(self, name: str) -> dict:
        stored = self.files[name]
        return {
            "file_name": name,
            "content_type": stored.content_type,
            "file_size": len(stored.data),
            "created_at": stored.created_at.isoformat(),
            "download_url": f"http://{STORAGE_HOST}/get/{name}",
        }


@pytest.fixture
def fake_storage() -> FakeStorage:
    return FakeStorage()


@pytest.fixture
def identity() -> UserIdentity:
    return UserIdentity(jwt="jwt-1", user_id="user-1")


@pytest.fixture
def http(fake_storage: FakeStorage) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(fake_storage.handle))


@pytest.fixture
def storage(identity: UserIdentity, http: httpx.AsyncClient) -> StorageClient:
    return StorageClient(identity, http)


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture(autouse=True)
def photoready_env(monkeypatch: pytest.MonkeyPatch) -> None:
    values = {
        "TOOLSTORE_API_BASE": f"http://{TOOLSTORE_HOST}/dev_api/v1",
        "TOOLSTORE_DEV_SLUG": "dev",
        "TOOLSTORE_TOOL_SLUG": "photoready",
        "TOOLSTORE_JWT": "env-jwt",
        "TOOLSTORE_USER_ID": "env-user",
    }
    for name, value in values.items():
        monkeypatch.setenv(name, value)


def noise_image(width: int, height: int, seed: int = 1) -> Image.Image:
    """Random pixels compress badly, so file sizes behave like detailed real photos."""
    rng = random.Random(seed)
    return Image.frombytes("RGB", (width, height), rng.randbytes(width * height * 3))


def to_bytes(image: Image.Image, fmt: str = "JPEG", **params: object) -> bytes:
    buf = io.BytesIO()
    image.save(buf, fmt, **params)
    return buf.getvalue()


PAPER = (226, 221, 210)


def signed_paper_image(
    lines: int = 1, size: tuple[int, int] = (2400, 1600), seed: int = 3,
    ink: tuple[int, int, int] = (25, 25, 35), underline: bool = False,
) -> Image.Image:
    """Phone photo of slightly grey, grainy paper with handwritten-looking strokes, one signature per line."""
    rng = random.Random(seed)
    width, height = size
    noise = np.random.default_rng(seed).integers(-10, 10, (height, width, 1))
    paper = Image.fromarray((np.array(PAPER) + noise).clip(0, 255).astype(np.uint8))
    draw = ImageDraw.Draw(paper)
    swing = height * 0.08 / lines
    for line in range(lines):
        middle = height * (line + 1) / (lines + 1)
        points = [
            (int(width * 0.2 + i * width * 0.6 / 80), int(middle + math.sin(i / 3) * swing + rng.uniform(-6, 6)))
            for i in range(81)
        ]
        draw.line(points, fill=ink, width=14)
        if underline:
            draw.line([(int(width * 0.2), int(middle + swing * 1.6)), (int(width * 0.8), int(middle + swing * 1.6))],
                      fill=ink, width=12)
    return paper


def signed_paper(lines: int = 1, size: tuple[int, int] = (2400, 1600), seed: int = 3, **style: object) -> bytes:
    return to_bytes(signed_paper_image(lines, size, seed, **style), quality=92)
