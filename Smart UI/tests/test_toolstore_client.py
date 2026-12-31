import httpx
import pytest
from mcp.server.lowlevel.server import request_ctx

from toolstore_client import ToolStoreClient, ToolStoreError


@pytest.fixture(autouse=True)
def signed_in(monkeypatch):
    monkeypatch.setenv("TOOLSTORE_JWT", "local-token")


def _client(reply) -> tuple[ToolStoreClient, list[httpx.Request]]:
    sent = []

    def answer(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        return reply(request) if callable(reply) else reply

    return ToolStoreClient("https://api.example/v1/", transport=httpx.MockTransport(answer)), sent


@pytest.mark.parametrize(
    "headers",
    [{"X-Toolstore-JWT": "asha", "X-Internal-Token": "pod"}, {"Authorization": "Bearer asha", "X-Internal-Token": "pod"}],
)
def test_the_sign_in_of_the_current_request_wins_over_the_local_one(headers):
    class Context:
        request = httpx.Request("POST", "http://tool/mcp", headers=headers)

    client, sent = _client(httpx.Response(200, json={}))
    current = request_ctx.set(Context())
    try:
        client.as_user("GET", "/x")
    finally:
        request_ctx.reset(current)
    assert sent[0].headers["authorization"] == "Bearer asha"
    assert sent[0].headers["x-internal-token"] == "pod"


def test_a_visitor_request_never_carries_the_owners_sign_in():
    client, sent = _client(httpx.Response(200, json={}))
    client.as_visitor("POST", "/x", {"name": "Ravi"})
    assert "authorization" not in sent[0].headers


def test_nothing_is_sent_without_a_sign_in(monkeypatch):
    monkeypatch.delenv("TOOLSTORE_JWT")
    client, sent = _client(httpx.Response(200, json=[]))
    with pytest.raises(ToolStoreError, match="Sign in"):
        client.as_user("GET", "/x")
    assert sent == []


@pytest.mark.parametrize(
    ("reply", "status", "message"),
    [
        (
            httpx.Response(409, json={"error": "Limit Reached", "message": "You already have 5 saved apps."}),
            409,
            "already have 5",
        ),
        (httpx.Response(429, json={"detail": {"message": "Please wait a minute."}}), 429, "wait a minute"),
        (httpx.Response(401, json={"message": "Authentication required"}), 401, "Sign in again"),
        (httpx.Response(422, json={"message": "Request validation failed"}), 400, "too long"),
        (httpx.Response(500, text="Traceback: secret"), 503, "can't reach its storage"),
    ],
)
def test_problems_become_messages_people_understand(reply, status, message):
    client, _ = _client(reply)
    with pytest.raises(ToolStoreError, match=message) as error:
        client.as_user("GET", "/x")
    assert error.value.status == status


def test_a_lost_connection_is_explained():
    def fail(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    client, _ = _client(fail)
    with pytest.raises(ToolStoreError, match="can't reach its storage"):
        client.as_user("GET", "/x")
