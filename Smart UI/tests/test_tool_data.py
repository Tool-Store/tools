"""Tool Store tells assistants what is in tool-data.yaml, so it has to match the server."""

import re
from pathlib import Path
from typing import get_args

import pytest
import yaml

import blocks
from constants import UI_RESOURCE_URI
from guide import BUILD_GUIDE
from server import create_server

MANIFEST = yaml.safe_load((Path(__file__).parent.parent / "tool-data.yaml").read_text(encoding="utf-8"))
FUNCTIONS = {function["name"]: function for function in MANIFEST["functions"]}


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.mark.anyio
async def test_functions_and_their_arguments_match_the_server(store):
    tools = {tool.name: tool.inputSchema for tool in await create_server(store).list_tools()}
    assert FUNCTIONS.keys() == tools.keys()
    for name, schema in tools.items():
        parameters = FUNCTIONS[name]["parameters"]
        assert parameters["properties"].keys() == schema["properties"].keys(), name
        assert set(parameters.get("required", [])) == set(schema.get("required", [])), name


def test_the_guide_is_included_word_for_word():
    assert FUNCTIONS["create_app"]["description"].startswith(BUILD_GUIDE)


def test_every_block_and_field_is_listed():
    listed = FUNCTIONS["create_app"]["description"].removeprefix(BUILD_GUIDE)
    kinds = [kind for kind in vars(blocks).values() if isinstance(kind, type) and issubclass(kind, blocks._Block)]
    described = 0
    for kind in kinds:
        if "type" not in kind.model_fields:
            continue
        described += 1
        name = get_args(kind.model_fields["type"].annotation)[0]
        line = re.search(rf"^- {name}: (.*?)(?=^- |\Z)", listed, re.MULTILINE | re.DOTALL).group(1)
        for field, details in kind.model_fields.items():
            if field in ("type", "show_if"):
                continue
            assert re.search(rf"\b{field}\b\*?", line), f"{name}.{field}"
            assert (f"{field}*" in line) == details.is_required(), f"{name}.{field}"
            for choice in get_args(details.annotation):
                if isinstance(choice, str):
                    assert choice in line, f"{name}.{field}: {choice}"
    assert described == 11


def test_tool_store_is_pointed_to_the_page_the_server_has():
    assert MANIFEST["ui_resource"] == UI_RESOURCE_URI
