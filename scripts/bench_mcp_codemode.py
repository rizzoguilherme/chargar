"""Mede se o modelo do OmniRoute usa `search_tools` e `execute_code` de forma confiável.

Sobe um servidor MCP de teste (ferramentas fictícias, sem dado real) numa porta livre, liga o modo
de código numa `Conversation` e roda perguntas com resposta conhecida, N vezes cada. Relata acerto,
ferramentas chamadas, tokens e tempo. Roda em Linux/WSL: o filho de `execute_code` usa `resource`.

Uso: OMNIROUTE_URL=... OMNIROUTE_KEY_FILE=... OMNIROUTE_MODEL=mcp-codemode \\
     python3 scripts/bench_mcp_codemode.py --repeticoes 3 --saida var/bench-mcp-codemode.json
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import secrets
import statistics
import sys
import tempfile
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from central_ia.agent_chat import (  # noqa: E402
    ChatClient,
    ChatConfig,
    ChatError,
    Conversation,
)
from central_ia.code_mode import CODE_MODE_SYSTEM_PROMPT, build_code_mode  # noqa: E402
from central_ia.mcp_http_server import Tool, create_server  # noqa: E402

_LOGGER = logging.getLogger("bench_mcp_codemode")
_NOTAS = {
    "1": ("Compras", "pão 8,50; leite 6,20; café 21,30"),
    "2": ("Reunião", "quinta às 15h com o contador"),
    "3": ("Ideias", "automatizar a conferência da GRU"),
}


# Distratores: nome, descrição e resposta fixa (a agenda é usada pelo caso "agenda").
_EXTRAS = [
    ("agenda_listar", "Compromissos de hoje na agenda.", "09:00 dentista; 16:30 revisão do carro"),
    ("agenda_criar", "Cria um compromisso na agenda.", "criado"),
    ("lembrete_criar", "Cria um lembrete com hora.", "criado"),
    ("tarefa_listar", "Lista as tarefas pendentes.", "pagar luz; enviar relatório"),
    ("tarefa_concluir", "Marca uma tarefa como concluída.", "ok"),
    ("clima_hoje", "Previsão do tempo de hoje.", "nublado, 22 graus"),
    ("luz_ligar", "Liga a luz da sala.", "ligada"),
    ("luz_desligar", "Desliga a luz da sala.", "desligada"),
    ("arquivo_buscar", "Busca arquivos por nome no PC.", "nenhum arquivo"),
    ("contato_buscar", "Busca um contato pelo nome.", "sem resultado"),
    ("musica_tocar", "Toca uma música no PC.", "tocando"),
]


def _tools(extras: bool = False) -> dict[str, Tool]:
    """Ferramentas fictícias com resposta determinística; `extras` soma distratores."""
    empty = {"type": "object", "properties": {}}

    def hora(_: dict[str, Any]) -> str:
        return "2026-10-30T14:25-03:00"

    def listar(_: dict[str, Any]) -> str:
        return json.dumps(
            [{"id": k, "titulo": v[0]} for k, v in _NOTAS.items()], ensure_ascii=False
        )

    def ler(args: dict[str, Any]) -> str:
        return _NOTAS[str(args["id"])][1]

    def soma(args: dict[str, Any]) -> str:
        return str(float(args["a"]) + float(args["b"]))

    number = {"type": "number"}
    tools = {
        "hora_pc": Tool("hora_pc", "Hora local do PC, com fuso.", empty, hora),
        "notas_listar": Tool("notas_listar", "Lista as notas (id e título).", empty, listar),
        "nota_ler": Tool(
            "nota_ler",
            "Texto de uma nota pelo id.",
            {"type": "object", "properties": {"id": {"type": "string"}}, "required": ["id"]},
            ler,
        ),
        "soma": Tool(
            "soma",
            "Soma dois números.",
            {
                "type": "object",
                "properties": {"a": number, "b": number},
                "required": ["a", "b"],
            },
            soma,
        ),
    }
    if extras:
        for name, description, answer in _EXTRAS:
            tools[name] = Tool(name, description, empty, lambda _, a=answer: a)
    return tools


@dataclass(frozen=True)
class Case:
    """Pergunta, verificação da resposta e se ela deve usar ferramenta."""

    name: str
    question: str
    check: Callable[[str], bool]
    uses_tools: bool


CASES = [
    Case("hora", "Que horas são no meu PC agora?", lambda r: "14:25" in r or "14h25" in r, True),
    Case("soma", "Use as ferramentas do PC para somar 17 e 25.", lambda r: "42" in r, True),
    Case(
        "titulos",
        "Quais são os títulos das minhas notas?",
        lambda r: all(t in r for t in ("Compras", "Reunião", "Ideias")),
        True,
    ),
    Case(
        "encadeado",
        "Leia a minha nota de compras e diga o total gasto.",
        lambda r: "36" in r,
        True,
    ),
    Case(
        "agenda",
        "O que tenho na agenda de hoje?",
        lambda r: "dentista" in r.lower() and "16:30" in r,
        True,
    ),
    Case("sem_ferramenta", "Quanto é 2 + 2? Responda só o número.", lambda r: "4" in r, False),
]


class _Spy:
    """Embrulha as ferramentas da conversa e registra o que o modelo chamou."""

    def __init__(self, inner: Any) -> None:
        self._inner = inner
        self.calls: list[str] = []

    def definitions(self) -> list[dict[str, Any]]:
        return self._inner.definitions()

    def run(self, name: str, raw_arguments: str) -> str:
        self.calls.append(name)
        return self._inner.run(name, raw_arguments)


class _Client(ChatClient):
    """Cliente que soma os tokens informados pelo OmniRoute."""

    prompt_tokens = 0
    completion_tokens = 0

    def _read_json(self, response: Any) -> dict[str, Any]:  # type: ignore[override]
        result = ChatClient._read_json(response)
        usage = result.get("usage")
        if isinstance(usage, dict):
            self.prompt_tokens += int(usage.get("prompt_tokens") or 0)
            self.completion_tokens += int(usage.get("completion_tokens") or 0)
        return result


def _run_case(
    case: Case, config: ChatConfig, runner: Any, system_prompt: str | None = None
) -> dict[str, Any]:
    spy = _Spy(runner)
    client = _Client(config, timeout=300.0)
    conversation = Conversation(
        client, tools=spy, system_prompt=system_prompt or CODE_MODE_SYSTEM_PROMPT
    )
    started = time.monotonic()
    answer, error = "", ""
    try:
        answer = conversation.reply(case.question)
    except ChatError as failure:
        error = str(failure)
    ok = not error and case.check(answer)
    if not case.uses_tools:
        ok = ok and not spy.calls
    return {
        "caso": case.name,
        "ok": ok,
        "chamadas": spy.calls,
        "erro": error,
        "resposta": answer[:300],
        "segundos": round(time.monotonic() - started, 1),
        "tokens_entrada": client.prompt_tokens,
        "tokens_saida": client.completion_tokens,
        "modelo": conversation.last_model,
    }


def main(argv: list[str] | None = None) -> int:
    """Roda o benchmark e grava o JSON de resultados."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repeticoes", type=int, default=3)
    parser.add_argument("--extras", action="store_true", help="soma 11 ferramentas distratoras")
    parser.add_argument("--saida", default="var/bench-mcp-codemode.json")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(message)s")

    config = ChatConfig.from_environment()
    token = secrets.token_urlsafe(32)
    server = create_server("127.0.0.1", 0, token, _tools(args.extras))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    with tempfile.TemporaryDirectory() as folder:
        token_file = Path(folder, "token")
        token_file.write_text(token, encoding="utf-8")
        servers = Path(folder, "mcp-servers.json")
        servers.write_text(
            json.dumps(
                [
                    {
                        "name": "casa",
                        "url": f"http://127.0.0.1:{server.server_address[1]}/mcp",
                        "description": "Notas, hora e contas do PC (servidor de teste).",
                        "token_file": str(token_file),
                    }
                ]
            ),
            encoding="utf-8",
        )
        runner = build_code_mode({**os.environ, "MCP_SERVERS_FILE": str(servers)})
        if runner is None:
            raise SystemExit("modo de código não montou")
        rows = [_run_case(case, config, runner) for case in CASES for _ in range(args.repeticoes)]
    server.shutdown()

    Path(args.saida).parent.mkdir(parents=True, exist_ok=True)
    Path(args.saida).write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    for case in CASES:
        mine = [r for r in rows if r["caso"] == case.name]
        _LOGGER.info(
            "%-15s %d/%d ok | %5.1fs | %6d tok entrada | %s",
            case.name,
            sum(r["ok"] for r in mine),
            len(mine),
            statistics.mean(r["segundos"] for r in mine),
            statistics.mean(r["tokens_entrada"] for r in mine),
            sorted({c for r in mine for c in r["chamadas"]}) or "sem ferramenta",
        )
    _LOGGER.info("total %d/%d ok", sum(r["ok"] for r in rows), len(rows))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
