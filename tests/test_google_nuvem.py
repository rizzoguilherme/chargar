"""Dado do Google (liberado à nuvem em 10/11): conta como leitura privada; PC desligado não executa."""

import json
from unittest.mock import Mock

import pytest

from central_ia.agent_chat import ChatConfig
from central_ia.code_mode import (
    GOOGLE_OFFLINE_TEXT,
    CallRefused,
    CodeModeTools,
    ServerCatalog,
    _guarded_call,
)
from central_ia.mcp_client import McpServer
from central_ia.modo_nuvem import CloudChatClient

_KEY = "synthetic-key-only"
_GMAIL = {
    "name": "gmail_buscar",
    "description": "Busca e-mails",
    "inputSchema": {"type": "object", "properties": {"q": {"type": "string"}}},
}
_BRAVE = {
    "name": "brave_web_search",
    "description": "Busca na web",
    "inputSchema": {"type": "object", "properties": {"q": {"type": "string"}}},
}


class Transport:
    """Servidor MCP falso: anuncia as ferramentas dadas e guarda cada `tools/call`."""

    def __init__(self, tools):
        self.tools = tools
        self.calls = []

    def __call__(self, url, headers, body, timeout):
        payload = json.loads(body)
        if payload["method"] == "initialize":
            return 200, json.dumps({"jsonrpc": "2.0", "id": payload["id"], "result": {}}).encode()
        if "id" not in payload:
            return 202, b""
        if payload["method"] == "tools/list":
            result = {"tools": self.tools}
        else:
            self.calls.append(payload["params"]["name"])
            result = {"content": [{"type": "text", "text": "dado"}], "isError": False}
        return 200, json.dumps({"jsonrpc": "2.0", "id": payload["id"], "result": result}).encode()


def _catalog(*, pc_online=None):
    casa = McpServer("casa", "http://127.0.0.1:8700/mcp", "PC de casa", _KEY)
    brave = McpServer("brave", "https://api.brave.example/mcp", "Busca", _KEY, cloud=True)
    transport = Transport([_GMAIL, _BRAVE])
    return ServerCatalog([casa, brave], transport=transport, pc_online=pc_online), transport


def test_pc_off_google_tool_answers_without_running():
    catalog, transport = _catalog(pc_online=lambda: False)
    tools = CodeModeTools(catalog)

    text = _guarded_call(catalog, "casa", "gmail_buscar", {"q": "x"}, tools._state)

    assert text == GOOGLE_OFFLINE_TEXT
    assert transport.calls == []
    assert tools.read_private is False


def test_brave_after_google_is_refused_like_any_private_read():
    catalog, _ = _catalog()
    tools = CodeModeTools(catalog)
    _guarded_call(catalog, "casa", "gmail_buscar", {"q": "x"}, tools._state)

    with pytest.raises(CallRefused, match="dados privados"):
        _guarded_call(catalog, "brave", "brave_web_search", {"q": "x"}, tools._state)


def test_pc_on_google_read_still_runs_locally():
    catalog, transport = _catalog(pc_online=lambda: True)
    tools = CodeModeTools(catalog)

    assert _guarded_call(catalog, "casa", "gmail_buscar", {"q": "x"}, tools._state) == "dado"
    assert transport.calls == ["gmail_buscar"]


def _cloud(online, responses):
    opener = Mock(side_effect=responses)
    notify = Mock()
    chat = CloudChatClient(
        ChatConfig("http://localhost:20128", _KEY, "mcp-codemode"),
        is_online=online,
        notify=notify,
        opener=opener,
    )
    return chat, opener, notify


def _local_ok():
    class Stream:
        status = 200

        def __init__(self):
            self.chunks = iter(
                [
                    b'data: {"choices":[{"index":0,"delta":{"content":"ok"}}]}\n\n',
                    b"data: [DONE]\n\n",
                ]
            )

        def read1(self, limit):
            return next(self.chunks, b"")

        def close(self):
            return None

    return Stream()


def test_pc_off_goes_to_cloud_model_even_with_google_data_in_the_session():
    class Json:
        status = 200

        def read(self, limit):
            return b'{"choices":[{"message":{"role":"assistant","content":"ok"}}]}'

        def close(self):
            return None

    chat, opener, notify = _cloud(lambda: False, [Json()])

    assert (
        chat.complete_message([{"role": "user", "content": "e-mails de hoje"}])["content"] == "ok"
    )
    assert json.loads(opener.call_args.args[0].data)["model"] == "mcp-codemode-nuvem"
    notify.assert_called_once()


def test_pc_on_keeps_the_local_model():
    chat, opener, _ = _cloud(lambda: True, [_local_ok()])

    assert chat.complete_message([])["content"] == "ok"
    assert json.loads(opener.call_args.args[0].data)["model"] == "mcp-codemode"


_CLOUD_CALLS = [
    ("zapier", "execute_zapier_read_action"),
    ("brave", "brave_web_search"),
    ("tavily", "tavily_search"),
    ("exa", "web_search_exa"),
    ("firecrawl", "firecrawl_search"),
]


@pytest.mark.parametrize(("server", "tool"), [c for c in _CLOUD_CALLS if c[0] != "zapier"])
def test_public_cloud_search_refused_after_google_read_in_the_same_message(server, tool):
    casa = McpServer("casa", "http://127.0.0.1:8700/mcp", "PC de casa", _KEY)
    cloud = [
        McpServer(name, f"https://{name}.example/mcp", "Nuvem", _KEY, cloud=True)
        for name in ("brave", "tavily", "exa", "firecrawl")
    ]
    anunciadas = [_GMAIL] + [{**_BRAVE, "name": t} for _, t in _CLOUD_CALLS]
    transport = Transport(anunciadas)
    catalog = ServerCatalog([casa, *cloud], transport=transport)
    tools = CodeModeTools(catalog)
    _guarded_call(catalog, "casa", "gmail_buscar", {"q": "x"}, tools._state)
    before = list(transport.calls)

    with pytest.raises(CallRefused, match="dados privados"):
        _guarded_call(catalog, server, tool, {"q": "x"}, tools._state)

    assert transport.calls == before


def test_google_server_on_e5_runs_even_with_pc_off():
    google = McpServer("google", "http://127.0.0.1:8712/mcp", "Google na e5", _KEY)
    transport = Transport([_GMAIL])
    catalog = ServerCatalog([google], transport=transport, pc_online=lambda: False)
    tools = CodeModeTools(catalog)

    assert _guarded_call(catalog, "google", "gmail_buscar", {"q": "x"}, tools._state) == "dado"
    assert transport.calls == ["gmail_buscar"]
    assert tools.read_private is True  # conta como leitura privada comum


def test_email_phrase_announces_the_google_server():
    from central_ia.code_mode import HybridTools

    google = McpServer("google", "http://127.0.0.1:8712/mcp", "Google na e5", _KEY)
    catalog = ServerCatalog([google], transport=Transport([_GMAIL]))
    tools = HybridTools(catalog)
    tools.select_for_message("leia meus e-mails de hoje")

    assert "gmail_buscar" in {d["function"]["name"] for d in tools.definitions()}


def test_obsidian_phrase_announces_the_obsidian_server():
    from central_ia.code_mode import HybridTools

    tool = {
        "name": "obsidian_buscar",
        "description": "Busca notas",
        "inputSchema": {"type": "object", "properties": {}},
    }
    server = McpServer("obsidian", "http://127.0.0.1:8713/mcp", "Cofre na e5", _KEY)
    tools = HybridTools(ServerCatalog([server], transport=Transport([tool])))
    tools.select_for_message("procure nas minhas notas do cofre")

    assert "obsidian_buscar" in {d["function"]["name"] for d in tools.definitions()}


def test_cloud_client_probes_the_model_port_not_the_mcp(monkeypatch):
    from central_ia import telegram_runtime as runtime

    probed = []
    monkeypatch.setattr(runtime, "_tcp_probe", lambda addr: probed.append(addr) or (lambda: True))
    values = {
        "OMNIROUTE_URL": "http://127.0.0.1:20128",
        "OMNIROUTE_KEY_FILE": "",
        "OMNIROUTE_MODEL": "mcp-codemode",
        "CHARGAR_MODO_NUVEM": "1",
        "PC_CHECK_ADDR": "pc:8700",
        "MODEL_CHECK_ADDR": "pc:8080",
    }
    monkeypatch.setattr(
        runtime.ChatConfig,
        "from_environment",
        lambda v: ChatConfig("http://x", _KEY, "mcp-codemode"),
    )
    monkeypatch.setattr(runtime, "build_code_mode", lambda *a, **k: None)

    runtime._build_conversation(values, notify=lambda text: None)

    assert probed == ["pc:8700", "pc:8080"]
