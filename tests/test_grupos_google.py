"""Frases sobre Google (tarefas, e-mail, drive) abrem o grupo `casa`, que tem as ferramentas Google."""

import json

import pytest

from central_ia.code_mode import HybridTools, ServerCatalog
from central_ia.mcp_client import McpServer

_KEY = "synthetic-key-only"
_TOOLS = [
    {"name": "tarefas_listar", "description": "Lista tarefas", "inputSchema": {"type": "object"}},
    {"name": "gmail_enviar", "description": "Envia e-mail", "inputSchema": {"type": "object"}},
    {"name": "drive_buscar", "description": "Busca no Drive", "inputSchema": {"type": "object"}},
]


def _transport(url, headers, body, timeout):
    payload = json.loads(body)
    if payload["method"] == "initialize":
        return 200, json.dumps({"jsonrpc": "2.0", "id": payload["id"], "result": {}}).encode()
    if "id" not in payload:
        return 202, b""
    return 200, json.dumps(
        {"jsonrpc": "2.0", "id": payload["id"], "result": {"tools": _TOOLS}}
    ).encode()


def _names_for(text):
    casa = McpServer("casa", "http://127.0.0.1:8700/mcp", "PC de casa", _KEY)
    tools = HybridTools(ServerCatalog([casa], transport=_transport))
    tools.select_for_message(text)
    return {d["function"]["name"] for d in tools.definitions()}


@pytest.mark.parametrize(
    ("text", "tool"),
    [
        ("liste minhas tarefas abertas do Google", "tarefas_listar"),
        ("envie um e-mail de teste", "gmail_enviar"),
        ("procure no drive o contrato", "drive_buscar"),
    ],
)
def test_google_phrases_open_casa_group(text, tool):
    assert tool in _names_for(text)
