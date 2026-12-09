"""Trava de alegação de ação no PC e print segurado enquanto há cartão pendente (12/11).

O Gemma disse "abri o WhatsApp", "enviei o print" e "mandei ao Claude" sem a ferramenta rodar,
e tirou o print antes de o dono aprovar o cartão que abria o app.
"""

from __future__ import annotations

import json
from typing import Any

from central_ia.agent_chat import Conversation
from central_ia.code_mode import ServerCatalog
from central_ia.mcp_http_server import Tool, ToolImage, dispatch
from central_ia.write_gate import WriteGate

_NO_ACTION = "Não executei nenhuma ferramenta; nada foi alterado."
_STILL_PENDING = "O pedido aguarda sua aprovação no cartão; ainda não foi feito."


class _Model:
    """Modelo com roteiro: cada item é um texto final ou uma lista de chamadas (nome, args)."""

    def __init__(self, *script: Any) -> None:
        self.script = list(script)
        self.seen: list[list[dict[str, Any]]] = []

    def complete_message(self, messages: list[dict[str, Any]], definitions: Any) -> dict:
        self.seen.append(list(messages))
        step = self.script.pop(0)
        if isinstance(step, str):
            return {"content": step}
        calls = [
            {"id": f"c{i}", "function": {"name": name, "arguments": json.dumps(args)}}
            for i, (name, args) in enumerate(step)
        ]
        return {"content": "", "tool_calls": calls}

    def complete(self, messages: list[dict[str, Any]]) -> str:
        return self.complete_message(messages, None)["content"]


class _Tools:
    """Ferramentas falsas: registram o que rodou como o catálogo real faz."""

    def __init__(self, gate: WriteGate | None = None) -> None:
        self.executed_tools: frozenset[str] = frozenset()
        self.gate = gate

    def definitions(self) -> list[dict[str, Any]]:
        return []

    def begin_message(self) -> None:
        self.executed_tools = frozenset()

    def run(self, name: str, arguments: str) -> str:
        if name == "pc_abrir" and self.gate is not None:
            return self.gate.request("casa", name, json.loads(arguments), lambda a: "ok")
        self.executed_tools = self.executed_tools | {name}
        return "ok"


def test_alegou_abrir_sem_ferramenta_ganha_correcao_e_depois_chama() -> None:
    model = _Model("Abri o WhatsApp, senhor.", [("pc_abrir_falso", {})], "Pronto.")
    conversation = Conversation(model, tools=_Tools())
    assert conversation.reply("abre o whatsapp") == "Pronto."
    assert "Correção do sistema: a abertura não aconteceu" in model.seen[1][-1]["content"]


def test_alegacao_insistente_vira_texto_fixo() -> None:
    model = _Model("Abri o WhatsApp.", "Já está aberto, senhor.")
    assert Conversation(model, tools=_Tools()).reply("abre o whatsapp") == _NO_ACTION


def test_alegacao_com_ferramenta_executada_passa() -> None:
    model = _Model([("pc_print", {})], "Tirei o print e enviei ao senhor.")
    tools = _Tools()
    assert Conversation(model, tools=tools).reply("me manda um print") == (
        "Tirei o print e enviei ao senhor."
    )


def test_cartao_pendente_nao_vale_como_abertura() -> None:
    gate = WriteGate()
    gate.bind(lambda text: 1)
    model = _Model(
        [("pc_abrir", {"alvo": "app:whatsapp"})],
        "Abri o WhatsApp, senhor.",
        "Abri o WhatsApp.",
    )
    reply = Conversation(model, tools=_Tools(gate), write_gate=gate).reply("abre o whatsapp")
    assert reply == _STILL_PENDING
    assert "não chame a ferramenta de novo" in model.seen[2][-1]["content"]


def test_sem_catalogo_nao_julga() -> None:
    assert Conversation(_Model("Abri o app.")).reply("oi") == "Abri o app."


# --- print segurado pelo catálogo enquanto há cartão pendente no mesmo pedido -------------

_JPEG = b"\xff\xd8\xff\xe0jpeg-falso"


def _catalog(gate: WriteGate, photos: list[bytes]) -> ServerCatalog:
    schema = {"type": "object", "properties": {"alvo": {"type": "string"}}}
    tools = {
        "pc_print": Tool("pc_print", "print", schema, lambda _: ToolImage("ok", _JPEG)),
        "pc_abrir": Tool("pc_abrir", "abrir", schema, lambda _: "Abrindo na tela do PC"),
    }

    def send(url: str, headers: Any, body: bytes, timeout: float) -> tuple:
        reply = dispatch(json.loads(body), tools)
        return (202, b"", {}) if reply is None else (200, json.dumps(reply).encode(), {})

    from central_ia.mcp_client import McpServer

    server = McpServer(
        name="casa", url="http://127.0.0.1:8700/mcp", description="PC", token="t" * 32
    )
    return ServerCatalog(
        [server], transport=send, write_gate=gate, send_photo=lambda n, d: photos.append(d)
    )


def test_print_espera_o_cartao_do_mesmo_pedido_e_roda_depois() -> None:
    gate = WriteGate()
    gate.bind(lambda text: 1)
    photos: list[bytes] = []
    catalog = _catalog(gate, photos)
    with gate.track_turn("abre o whatsapp e me manda um print"):
        catalog.call("casa", "pc_abrir", {"alvo": "app:whatsapp"})
        assert catalog.call("casa", "pc_print", {}).startswith("Adiado")
        assert photos == [] and "pc_print" not in catalog.executed
    gate.handle_decision(1, True)  # botão Confirmar no cartão (id 1)
    assert "pc_abrir" in catalog.executed
    with gate.track_turn("", continuation=True):
        assert "enviada ao dono" in catalog.call("casa", "pc_print", {})
    assert photos == [_JPEG] and "pc_print" in catalog.executed
    catalog.reset_executed()
    assert catalog.executed == frozenset()


def test_print_sem_cartao_pendente_roda_na_hora() -> None:
    gate = WriteGate()
    photos: list[bytes] = []
    catalog = _catalog(gate, photos)
    with gate.track_turn("me manda um print"):
        catalog.call("casa", "pc_print", {})
    assert photos == [_JPEG]


def test_e_ai_do_agente_exige_consultar_o_resultado() -> None:
    """Print de 12/11, 17:52: "Ainda aguardando o retorno do agente" sem agente_resultado."""
    model = _Model("Ainda aguardando o retorno do agente, senhor.", "Aguardo a resposta do Codex.")
    assert Conversation(model, tools=_Tools()).reply("e aí?") == _NO_ACTION
    consultou = _Model([("agente_resultado", {})], "O Codex ainda não respondeu, senhor.")
    assert Conversation(consultou, tools=_Tools()).reply("e aí?") == (
        "O Codex ainda não respondeu, senhor."
    )
