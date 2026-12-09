"""Escritas Google só existem para o Chargar (token de escrita); outros clientes só leem."""

import http.client
import json
import threading
from unittest.mock import patch

import pytest

from central_ia.mcp_http_server import GOOGLE_WRITE_TOOLS, Tool, create_server, main

READ_TOKEN = "token-leitura-0123456789abcdef012345"  # noqa: S105
WRITE_TOKEN = "token-escrita-0123456789abcdef01234"  # noqa: S105
READS = ["gmail_buscar", "drive_ler", "planilha_google_ler", "tarefas_listar", "agora"]


def _tools(calls):
    def make(name):
        def handler(arguments):
            calls.append(name)
            return "ok"

        return Tool(name, "d", {"type": "object"}, handler)

    return {name: make(name) for name in [*READS, *sorted(GOOGLE_WRITE_TOOLS)]}


@pytest.fixture
def served():
    calls = []

    def start(write_token):
        server = create_server("127.0.0.1", 0, READ_TOKEN, _tools(calls), write_token)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        servers.append((server, thread))
        return server.server_address[1]

    servers = []
    yield start, calls
    for server, thread in servers:
        server.shutdown()
        server.server_close()
        thread.join(5)


def rpc(port, token, method, params=None):
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}})
    connection.request(
        "POST", "/mcp", body, {"Authorization": f"Bearer {token}", "Content-Length": str(len(body))}
    )
    response = connection.getresponse()
    raw = response.read()
    connection.close()
    return response.status, (json.loads(raw) if raw else None)


def names(port, token):
    status, reply = rpc(port, token, "tools/list")
    assert status == 200
    return {tool["name"] for tool in reply["result"]["tools"]}


def test_read_client_does_not_see_google_writes(served):
    start, _ = served
    port = start(WRITE_TOKEN)
    assert names(port, READ_TOKEN) == set(READS)


def test_read_client_cannot_call_google_writes(served):
    start, calls = served
    port = start(WRITE_TOKEN)
    for name in sorted(GOOGLE_WRITE_TOOLS):
        _, reply = rpc(port, READ_TOKEN, "tools/call", {"name": name, "arguments": {}})
        assert "error" in reply and "result" not in reply, name
    assert calls == []


def test_read_client_still_reads(served):
    start, calls = served
    port = start(WRITE_TOKEN)
    _, reply = rpc(port, READ_TOKEN, "tools/call", {"name": "gmail_buscar", "arguments": {}})
    assert reply["result"]["isError"] is False and calls == ["gmail_buscar"]


def test_chargar_token_sees_and_calls_everything(served):
    start, calls = served
    port = start(WRITE_TOKEN)
    assert names(port, WRITE_TOKEN) == set(READS) | GOOGLE_WRITE_TOOLS
    _, reply = rpc(port, WRITE_TOKEN, "tools/call", {"name": "gmail_enviar", "arguments": {}})
    assert reply["result"]["isError"] is False and calls == ["gmail_enviar"]


def test_without_write_token_nobody_writes(served):
    start, calls = served
    port = start(None)
    assert names(port, READ_TOKEN) == set(READS)
    assert rpc(port, WRITE_TOKEN, "tools/list")[0] == 401
    _, reply = rpc(port, READ_TOKEN, "tools/call", {"name": "drive_apagar", "arguments": {}})
    assert "error" in reply and calls == []


@pytest.mark.parametrize("token", ["", "errado-0123456789abcdef0123456789ab", READ_TOKEN + "x"])
def test_unknown_token_is_401(served, token):
    start, _ = served
    assert rpc(start(WRITE_TOKEN), token, "tools/list")[0] == 401


def test_write_list_covers_every_google_write_tool(tmp_path):
    from central_ia.google_common import ALL_SCOPES
    from central_ia.mcp_http_server import _optional_modules
    from central_ia.write_gate import is_write_tool

    path = tmp_path / "t.json"
    path.write_text(
        json.dumps(
            {
                "client_id": "c",
                "client_secret": "s",
                "refresh_token": "r",
                "scope": " ".join(ALL_SCOPES),
            }
        ),
        encoding="utf-8",
    )
    with patch("central_ia.mcp_http_server.sys.platform", "linux"):
        found = _optional_modules({"GOOGLE_CALENDAR_TOKEN_FILE": str(path)})
    assert {name for name in found if is_write_tool(name)} == GOOGLE_WRITE_TOOLS


def test_main_rejects_same_token_for_read_and_write(tmp_path):
    token = tmp_path / "t"
    token.write_text(READ_TOKEN, encoding="utf-8")
    env = {"MCP_TOKEN_FILE": str(token), "MCP_WRITE_TOKEN_FILE": str(token)}
    with patch("central_ia.mcp_http_server.create_server") as create, pytest.raises(SystemExit):
        main(env)
    create.assert_not_called()


def test_main_passes_write_token_read_from_file(tmp_path):
    read, write = tmp_path / "r", tmp_path / "w"
    read.write_text(READ_TOKEN, encoding="utf-8")
    write.write_text(WRITE_TOKEN + "\n", encoding="utf-8")
    env = {
        "MCP_TOKEN_FILE": str(read),
        "MCP_WRITE_TOKEN_FILE": str(write),
        "MCP_DEMO": "0",
    }
    with (
        patch("central_ia.mcp_http_server.sys.platform", "linux"),
        patch("central_ia.mcp_http_server.create_server") as create,
    ):
        create.return_value.server_address = ("127.0.0.1", 1)
        create.return_value.serve_forever.side_effect = KeyboardInterrupt
        main(env)
    assert create.call_args.args[3] == {} and create.call_args.args[4] == WRITE_TOKEN


def test_main_unreadable_write_token_file_is_fatal(tmp_path):
    read = tmp_path / "r"
    read.write_text(READ_TOKEN, encoding="utf-8")
    env = {"MCP_TOKEN_FILE": str(read), "MCP_WRITE_TOKEN_FILE": str(tmp_path / "nao")}
    with pytest.raises(SystemExit):
        main(env)
