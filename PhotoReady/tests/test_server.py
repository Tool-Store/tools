import json
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest
from conftest import FakeStorage, noise_image, signed_paper, to_bytes
from mcp.server.fastmcp.exceptions import ToolError

from server import create_server

pytestmark = pytest.mark.anyio

FIXTURES = Path(__file__).parent / "fixtures"
EXPECTED_TOOLS = {
    "list_my_files", "delete_my_files", "resize_to_spec", "compress_pdf", "photos_to_pdf",
    "list_presets", "make_id_photo", "make_print_sheet", "prepare_signature", "get_upload_link",
}


@pytest.fixture
def env_storage() -> FakeStorage:
    # Outside a request the server uses the env identity (TOOLSTORE_USER_ID=env-user). The server checks file
    # age against the real clock, so the fake files are dated now (a fixed date made this test fail a day later).
    return FakeStorage(user_id="env-user", now=datetime.now(UTC))


@pytest.fixture
def server(env_storage: FakeStorage):
    return create_server(http=httpx.AsyncClient(transport=httpx.MockTransport(env_storage.handle)))


def _payload(result: object) -> dict:
    content = result[0] if isinstance(result, tuple) else result
    return json.loads(content[0].text)


async def test_registers_all_tools(server) -> None:
    assert {tool.name for tool in await server.list_tools()} == EXPECTED_TOOLS


async def test_preset_ids_are_listed_in_descriptions(server) -> None:
    tools = {tool.name: tool for tool in await server.list_tools()}

    assert "us_visa" in json.dumps(tools["make_id_photo"].inputSchema)
    assert "in_ssc_signature" in json.dumps(tools["prepare_signature"].inputSchema)


async def test_list_presets_by_country(server) -> None:
    presets = _payload(await server.call_tool("list_presets", {"country": "us"}))["presets"]

    assert {p["id"] for p in presets} == {"us_passport", "us_passport_online", "us_visa", "us_dv_lottery"}


async def test_unknown_preset_is_refused_before_any_download(server, env_storage: FakeStorage) -> None:
    with pytest.raises(ToolError, match="Unknown photo preset"):
        await server.call_tool("make_id_photo", {"file_name": "uploads/me.jpg", "preset": "uk_passport"})

    assert env_storage.requests == []


async def test_photo_problems_reach_the_ai(server, env_storage: FakeStorage) -> None:
    env_storage.add("uploads/me.jpg", (FIXTURES / "one_person_frontal.jpg").read_bytes())

    with pytest.raises(ToolError, match="too small for US visa"):
        await server.call_tool("make_id_photo", {"file_name": "uploads/me.jpg", "preset": "us_visa"})


async def test_prepare_signature_end_to_end(server, env_storage: FakeStorage) -> None:
    env_storage.add("uploads/sign.jpg", signed_paper())

    result = _payload(await server.call_tool("prepare_signature", {"file_name": "uploads/sign.jpg",
                                                                    "preset": "in_ssc_signature"}))

    assert result["file_name"] == "results/sign-in_ssc_signature.jpg"


async def test_resize_to_spec_end_to_end(server, env_storage: FakeStorage) -> None:
    env_storage.add("uploads/me.jpg", to_bytes(noise_image(800, 800)))

    result = await server.call_tool(
        "resize_to_spec", {"file_name": "uploads/me.jpg", "width_px": 600, "height_px": 600, "max_kb": 240}
    )

    assert _payload(result)["file_name"] == "results/me-600x600.jpg"


async def test_resize_to_spec_keeps_own_size_when_sizes_are_left_out(server, env_storage: FakeStorage) -> None:
    env_storage.add("uploads/me.jpg", to_bytes(noise_image(700, 500)))

    result = await server.call_tool("resize_to_spec", {"file_name": "uploads/me.jpg", "max_kb": 240, "width_px": 350})

    assert (_payload(result)["width_px"], _payload(result)["height_px"]) == (350, 250)


async def test_rejects_out_of_range_size(server) -> None:
    with pytest.raises(ToolError):
        await server.call_tool("resize_to_spec", {"file_name": "uploads/me.jpg", "width_px": 10, "height_px": 600, "max_kb": 240})


async def test_rejects_unknown_fit_mode(server) -> None:
    with pytest.raises(ToolError):
        await server.call_tool(
            "resize_to_spec", {"file_name": "uploads/me.jpg", "width_px": 600, "height_px": 600, "max_kb": 240, "fit": "zoom"}
        )


async def test_user_errors_reach_the_ai(server) -> None:
    with pytest.raises(ToolError, match="list_my_files"):
        await server.call_tool("compress_pdf", {"file_name": "uploads/missing.pdf", "max_kb": 100})


async def test_get_upload_link(server) -> None:
    link = _payload(await server.call_tool("get_upload_link", {}))

    assert link["upload_url"].startswith("https://site.test/upload/")
    assert "list_my_files" in link["next_step"]


async def test_list_and_delete(server, env_storage: FakeStorage) -> None:
    env_storage.add("uploads/me.jpg", b"x")

    listed = await server.call_tool("list_my_files", {})
    deleted = await server.call_tool("delete_my_files", {"delete_all": True})

    assert "uploads/me.jpg" in json.dumps(_payload(listed))
    assert _payload(deleted)["deleted"] == ["uploads/me.jpg"]
    assert env_storage.files == {}
