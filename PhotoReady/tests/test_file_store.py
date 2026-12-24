import pytest
from conftest import NOW, FakeStorage

from file_store import FileStore, result_name
from toolstore_client import StorageClient

pytestmark = pytest.mark.anyio


@pytest.fixture
def store(storage: StorageClient) -> FileStore:
    return FileStore(storage, now=lambda: NOW)


async def test_list_shows_kind_size_and_deletion_time(store: FileStore, fake_storage: FakeStorage) -> None:
    fake_storage.add("uploads/me.jpg", b"x" * 2048, age_hours=3)
    fake_storage.add("results/me-600x600.jpg", b"x" * 1024, age_hours=1)

    files = (await store.list_files())["files"]

    assert files == [
        {"file_name": "uploads/me.jpg", "kind": "upload", "size_kb": 2.0, "age_minutes": 180, "deleted_in_hours": 21},
        {"file_name": "results/me-600x600.jpg", "kind": "result", "size_kb": 1.0, "age_minutes": 60,
         "deleted_in_hours": 23},
    ]


async def test_files_older_than_a_day_are_deleted(store: FileStore, fake_storage: FakeStorage) -> None:
    fake_storage.add("uploads/old.jpg", b"x", age_hours=25)
    fake_storage.add("uploads/new.jpg", b"x", age_hours=1)

    files = (await store.list_files())["files"]

    assert [f["file_name"] for f in files] == ["uploads/new.jpg"]
    assert list(fake_storage.files) == ["uploads/new.jpg"]


async def test_save_result_returns_link_and_cleans_up(store: FileStore, fake_storage: FakeStorage) -> None:
    fake_storage.add("results/stale.jpg", b"x", age_hours=30)

    saved = await store.save_result("results/me-600x600.jpg", b"x" * 1536, "image/jpeg")

    assert saved == {
        "file_name": "results/me-600x600.jpg",
        "size_kb": 1.5,
        "download_url": "https://api.test/v1/tool-download-links/code-results/me-600x600.jpg",
        "link_expires_at": "2026-12-04T12:00:00Z",
        "deleted_in_hours": 24,
    }
    assert "results/stale.jpg" not in fake_storage.files


async def test_upload_link_tells_the_ai_what_comes_next(store: FileStore) -> None:
    link = await store.upload_link()

    assert link["upload_url"] == "https://site.test/upload/link-token"
    assert (link["max_files"], link["max_file_mb"]) == (10, 15)
    assert "list_my_files" in link["next_step"]


async def test_read_returns_file(store: FileStore, fake_storage: FakeStorage) -> None:
    fake_storage.add("uploads/me.jpg", b"photo")

    assert await store.read("uploads/me.jpg") == b"photo"


@pytest.mark.parametrize("name", ["../secrets.json", "uploads/../x.jpg", "other/me.jpg", "uploads/", "uploads/a\\b.jpg"])
async def test_read_rejects_unsafe_names(store: FileStore, name: str) -> None:
    with pytest.raises(ValueError, match="list_my_files"):
        await store.read(name)


async def test_delete_one_file(store: FileStore, fake_storage: FakeStorage) -> None:
    fake_storage.add("uploads/a.jpg", b"x")
    fake_storage.add("uploads/b.jpg", b"x")

    assert await store.delete(file_name="uploads/a.jpg") == {"deleted": ["uploads/a.jpg"]}
    assert list(fake_storage.files) == ["uploads/b.jpg"]


async def test_delete_all_files(store: FileStore, fake_storage: FakeStorage) -> None:
    fake_storage.add("uploads/a.jpg", b"x")
    fake_storage.add("results/a-600x600.jpg", b"x")

    deleted = (await store.delete(delete_all=True))["deleted"]

    assert sorted(deleted) == ["results/a-600x600.jpg", "uploads/a.jpg"]
    assert fake_storage.files == {}


@pytest.mark.parametrize(("file_name", "delete_all"), [(None, False), ("uploads/a.jpg", True)])
async def test_delete_needs_exactly_one_choice(store: FileStore, file_name: str | None, delete_all: bool) -> None:
    with pytest.raises(ValueError, match="either"):
        await store.delete(file_name=file_name, delete_all=delete_all)


async def test_delete_refuses_a_file_that_does_not_exist(store: FileStore, fake_storage: FakeStorage) -> None:
    fake_storage.add("uploads/a.jpg", b"x")

    with pytest.raises(FileNotFoundError, match="no file named uploads/b.jpg"):
        await store.delete(file_name="uploads/b.jpg")
    assert list(fake_storage.files) == ["uploads/a.jpg"]


async def test_no_files_tells_the_ai_to_send_an_upload_link(store: FileStore) -> None:
    listed = await store.list_files()
    deleted = await store.delete(delete_all=True)

    assert listed["files"] == [] and "get_upload_link" in listed["note"]
    assert deleted["deleted"] == [] and "get_upload_link" in deleted["note"]


def test_result_name_is_safe_and_descriptive() -> None:
    assert result_name("uploads/My Photo (1).HEIC", "600x600", "jpg") == "results/My-Photo-1-600x600.jpg"
    assert result_name("uploads/###.pdf", "small", "pdf") == "results/file-small.pdf"
