"""Servidor MCP `notion` na e5: lista de permitidas, privacidade e escrita pelo gate (sem rede)."""

import json
from unittest.mock import Mock

import pytest

from central_ia import mcp_http_server
from central_ia.code_mode import (
    ALLOWED_TOOLS,
    CallRefused,
    ServerCatalog,
    _answer_call,
    _NOTION_TOOLS,
    _RunState,
    _blurb,
)
from central_ia.mcp_client import McpServer
from central_ia.notion_tools import NotionTools
from central_ia.write_gate import WriteGate, is_write_tool
from tests.test_mcp_code_mode import FakeMcpTransport

_KEY = "token-sintetico-0123456789abcdef0123"
_PAGINA = "a" * 32
_ARGUMENTOS = {
    "notion_criar_pagina": {"titulo": "Ideia", "texto": "corpo"},
    "notion_atualizar_titulo": {"pagina": _PAGINA, "titulo": "Novo"},
    "notion_arquivar_pagina": {"pagina": _PAGINA},
    "notion_anexar_texto": {"pagina": _PAGINA, "texto": "mais"},
}
_ROTULOS = {
    "notion_criar_pagina": "Notion: criar página",
    "notion_atualizar_titulo": "Notion: renomear página",
    "notion_arquivar_pagina": "Notion: arquivar página",
    "notion_anexar_texto": "Notion: acrescentar texto",
}


def _definicao(tool):
    return {"name": tool.name, "description": tool.description, "inputSchema": tool.input_schema}


class _PorPorta(FakeMcpTransport):
    """Cada porta anuncia as suas ferramentas; `tools/call` devolve `feito:<nome>`."""

    def __init__(self, por_porta):
        super().__init__()
        self.por_porta = por_porta

    def __call__(self, url, headers, body, timeout):
        self.tools = self.por_porta[url.split("//")[1].split("/")[0]]
        return super().__call__(url, headers, body, timeout)


def _montar(gate=None):
    """Catálogo com `casa` (Obsidian), `notion` (as do módulo real mais uma intrusa) e Tavily."""
    notion = [_definicao(t) for t in NotionTools("fake").tools().values()]
    intrusa = {"name": "notion_apagar_banco", "description": "x", "inputSchema": {"type": "object"}}
    casa = [
        {"name": "ler", "description": "Lê", "inputSchema": {"type": "object", "properties": {}}},
        {
            "name": "obsidian_criar",
            "description": "Cria",
            "inputSchema": {"type": "object", "properties": {}},
        },
    ]
    busca = {"name": "tavily_search", "description": "Web", "inputSchema": {"type": "object"}}
    transport = _PorPorta(
        {
            "127.0.0.1:8700": casa,
            "127.0.0.1:8706": [*notion, intrusa],
            "tavily.local": [busca],
        }
    )
    servers = [
        McpServer("casa", "http://127.0.0.1:8700/mcp", "Casa", _KEY),
        McpServer("notion", "http://127.0.0.1:8706/mcp", "Notion", _KEY),
        McpServer("tavily", "https://tavily.local/mcp", "Web", _KEY, cloud=True),
    ]
    return ServerCatalog(servers, transport=transport, write_gate=gate), transport


def _chamadas(transport):
    return [r["params"]["name"] for _, _, r in transport.requests if r["method"] == "tools/call"]


def test_lista_do_modulo_e_da_lista_de_permitidas_coincidem():
    assert set(NotionTools("fake").tools()) == _NOTION_TOOLS == ALLOWED_TOOLS["notion"]


def test_so_anuncia_e_so_chama_as_permitidas():
    catalog, transport = _montar()

    texto = catalog.describe("notion")

    for nome in _NOTION_TOOLS:
        assert nome in texto
    assert "notion_apagar_banco" not in texto
    with pytest.raises(CallRefused):
        catalog.call("notion", "notion_apagar_banco", {})
    assert _chamadas(transport) == []


def test_casa_segue_anunciando_o_que_tem_sem_lista():
    catalog, _ = _montar()

    texto = catalog.describe("obsidian")

    assert "obsidian_criar" in texto
    assert "notion_" not in texto.split("servidor notion")[0]


def test_notion_e_local_privado_nao_nuvem():
    catalog, transport = _montar()
    estado = _RunState()

    assert catalog.is_cloud("notion") is False

    leitura = _answer_call(
        {"server": "notion", "tool": "notion_buscar", "arguments": {"consulta": "x"}},
        catalog,
        estado,
    )
    assert leitura["ok"] is True
    assert estado.read_private is True
    nuvem = _answer_call(
        {"server": "tavily", "tool": "tavily_search", "arguments": {}}, catalog, estado
    )
    assert nuvem["ok"] is False
    assert "nuvem bloqueada" in nuvem["error"]
    assert "tavily_search" not in _chamadas(transport)


@pytest.mark.parametrize("tool", sorted(_ARGUMENTOS))
def test_escrita_no_notion_so_depois_do_confirmo(tool):
    gate = WriteGate()
    notify = Mock(return_value=1)
    gate.bind(notify)
    catalog, transport = _montar(gate)

    resposta = catalog.call("notion", tool, _ARGUMENTOS[tool])

    assert "Nada foi gravado" in resposta
    cartao = notify.call_args.args[0]
    assert _ROTULOS[tool] in cartao
    assert f"notion.{tool}" in cartao
    assert tool not in _chamadas(transport)  # a leitura do título do cartão não é escrita

    assert gate.handle_decision(1, True) == f"Gravado: feito:{tool}"
    assert _chamadas(transport).count(tool) == 1
    chamada = [
        r
        for _, _, r in transport.requests
        if r["method"] == "tools/call" and r["params"]["name"] == tool
    ][0]
    assert chamada["params"]["arguments"] == _ARGUMENTOS[tool]


def test_escrita_sem_gate_e_recusada():
    catalog, transport = _montar(gate=None)

    with pytest.raises(CallRefused, match="escrita desativada"):
        catalog.call("notion", "notion_criar_pagina", _ARGUMENTOS["notion_criar_pagina"])

    assert _chamadas(transport) == []


def test_leituras_do_notion_nao_sao_escrita():
    for nome in ("notion_buscar", "notion_ler_pagina"):
        assert not is_write_tool(nome)
    for nome in _ARGUMENTOS:
        assert is_write_tool(nome)


def test_texto_de_servidor_nao_menciona_notion_no_casa():
    assert "Notion" not in _blurb("casa")
    assert "Notion" in _blurb("notion")


def test_modulo_carrega_na_e5_sem_windows(monkeypatch, tmp_path):
    token = tmp_path / "notion.key"
    token.write_text(_KEY, encoding="utf-8")
    monkeypatch.setattr(mcp_http_server.sys, "platform", "linux")  # na e5 não há PcTools

    ferramentas = mcp_http_server._optional_modules({"NOTION_TOKEN_FILE": str(token)})

    assert set(ferramentas) == _NOTION_TOOLS
    json.dumps([t.input_schema for t in ferramentas.values()])
