"""Log de falha do servidor MCP: tipo do erro, motivo só de ValueError, nada nas respostas."""

import logging

from central_ia.mcp_http_server import Tool, _call


def _tool(handler):
    return {"t": Tool(name="t", description="d", input_schema={"type": "object"}, handler=handler)}


def test_valueerror_loga_tipo_e_motivo_e_cliente_nao_recebe_detalhe(caplog):
    def boom(_args):
        raise ValueError("NOTION_DEFAULT_PARENT_ID obrigatório para pai vazio")

    with caplog.at_level(logging.WARNING):
        out = _call(1, {"name": "t", "arguments": {}}, _tool(boom))
    assert out["result"]["isError"] is True
    assert "NOTION_DEFAULT_PARENT_ID" not in str(out)
    assert "ValueError: NOTION_DEFAULT_PARENT_ID" in caplog.text


def test_keyerror_loga_so_o_tipo(caplog):
    def boom(_args):
        raise KeyError("segredo-do-usuario")

    with caplog.at_level(logging.WARNING):
        _call(1, {"name": "t", "arguments": {}}, _tool(boom))
    assert "KeyError" in caplog.text
    assert "segredo-do-usuario" not in caplog.text
