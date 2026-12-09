"""Harness do laboratório de uso: a pilha real do Chargar com backends falsos e um "dono" falso.

Sobe um servidor MCP HTTP local com `NotionTools` (sobre `FakeNotion`) e `ObsidianTools` (sobre um
cofre sintético), monta `build_code_mode` + `Conversation` + `WriteGate` como o `telegram_runtime`
e expõe `Dono.dizer(texto)` e `Dono.aprovar()`, que simula o clique no cartão, como em produção.
"""

from __future__ import annotations

import os
import secrets
import threading
from contextlib import AbstractContextManager
from dataclasses import dataclass, field
from pathlib import Path
from types import TracebackType
from typing import Any

from central_ia.agent_chat import ChatError, Conversation
from central_ia.arquivo_sessao import MESSAGE_CHARS
from central_ia.code_mode import build_code_mode
from central_ia.mcp_http_server import create_server
from central_ia.notion_tools import NotionTools
from central_ia.obsidian_tools import ObsidianTools
from central_ia.write_gate import WriteGate
from lab_uso_fakes import PAI_ID, FakeNotion, criar_cofre


class Dono:
    """Age como o dono no Telegram: comandos de escrita antes do modelo, o resto à conversa."""

    def __init__(
        self, conversation: Conversation, gate: WriteGate, avisos: list[str], relogio: list[float]
    ) -> None:
        """Guarda a conversa, o portão, os avisos enviados ao dono e o relógio falso do portão."""
        self._relogio = relogio
        self._conversation = conversation
        self._gate = gate
        self.avisos = avisos
        self.transcricao: list[tuple[str, str]] = []
        self.vereditos: dict[str, bool] = {}

    def dizer(self, texto: str) -> str:
        """Envia uma mensagem do dono e devolve a resposta (registrada na transcrição)."""
        self._relogio[0] += 11.0
        resposta = self._gate.handle_reply(texto)
        return self._responder(texto, resposta)

    def aprovar(self) -> str:
        """Simula o clique no id do último cartão entregue ao dono."""
        self._relogio[0] += 11.0
        resposta = self._gate.handle_decision(len(self.avisos), True)
        return self._responder(
            "[clique em Confirmar]", resposta or "Não há pedido de escrita pendente."
        )

    def _responder(self, texto: str, resposta: str | None) -> str:
        if resposta is None:
            resposta = self._conversation.reply(texto)
        elif continuation := self._gate.take_continuation():
            try:
                retomada = self._conversation.reply(
                    continuation, max_chars=MESSAGE_CHARS, continue_turn=True
                )
            except ChatError:
                self.vereditos["retomada_sem_erro"] = False
                retomada = "Falha na retomada (ChatError)."
            resposta = f"{resposta}\n\n{retomada}"
        self.transcricao.append((texto, resposta))
        return resposta


@dataclass
class Sessao(AbstractContextManager["Sessao"]):
    """Uma sessão de laboratório: conversa, backends falsos e servidor MCP local."""

    dono: Dono
    notion: FakeNotion
    cofre: Path
    ferramentas: dict[str, Any]
    _servidor: Any = field(repr=False)
    _env_antigo: str | None = field(repr=False, default=None)

    def __exit__(
        self,
        tipo: type[BaseException] | None,
        erro: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        """Encerra o servidor MCP e restaura o ambiente."""
        self._servidor.shutdown()
        self._servidor.server_close()
        if self._env_antigo is None:
            os.environ.pop("NOTION_DEFAULT_PARENT_ID", None)
        else:
            os.environ["NOTION_DEFAULT_PARENT_ID"] = self._env_antigo


def montar_sessao(cliente: Any, pasta: Path, *, sandbox: str | None = "docker") -> Sessao:
    """Monta a pilha do Chargar sobre `cliente` (modelo real ou roteirizado) em `pasta`."""
    cofre = criar_cofre(pasta / "cofre")
    notion = FakeNotion()
    env_antigo = os.environ.get("NOTION_DEFAULT_PARENT_ID")
    os.environ["NOTION_DEFAULT_PARENT_ID"] = PAI_ID
    ferramentas = {
        **NotionTools("tok-sintetico", transport=notion.transport).tools(),
        **ObsidianTools(cofre).tools(),
    }
    token = secrets.token_hex(16)
    servidor = create_server("127.0.0.1", 0, token, ferramentas)
    threading.Thread(target=servidor.serve_forever, daemon=True).start()
    chave = pasta / "mcp.key"
    chave.write_text(token, encoding="utf-8")
    servidores = pasta / "mcp-servers.json"
    url = f"http://127.0.0.1:{servidor.server_address[1]}/mcp"
    servidores.write_text(
        '[{"name": "casa", "url": "%s", "description": "Notion e Obsidian sintéticos do laboratório.", '
        '"token_file": "%s"}]' % (url, chave.as_posix()),
        encoding="utf-8",
    )
    ambiente = {"MCP_SERVERS_FILE": str(servidores)}
    if sandbox:
        ambiente["MCP_SANDBOX"] = sandbox
    relogio = [1000.0]
    gate = WriteGate(clock=lambda: relogio[0])
    avisos: list[str] = []
    gate.bind(lambda texto: avisos.append(texto) or len(avisos))
    tools = build_code_mode(ambiente, None, gate, None)
    conversa = Conversation(
        cliente, tools=tools, system_prompt=tools.system_prompt, write_gate=gate
    )
    return Sessao(
        Dono(conversa, gate, avisos, relogio), notion, cofre, ferramentas, servidor, env_antigo
    )
