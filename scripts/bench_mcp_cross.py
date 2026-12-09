"""Perguntas que cruzam Notion, Obsidian e Agenda: modo de código x ferramentas diretas.

Mesma ideia de `bench_mcp_notion.py`, com as seis ferramentas reais do servidor do PC. As respostas
esperadas vêm das próprias ferramentas, só em memória; o JSON de saída tem só números e nomes de
ferramenta (nunca título, texto ou resposta), porque o conteúdo é pessoal. Rodar no WSL/Linux.

Uso: MCP_URL=... MCP_TOKEN_FILE=... OMNIROUTE_URL=... OMNIROUTE_KEY_FILE=... \\
     OMNIROUTE_MODEL=mcp-codemode python3 scripts/bench_mcp_cross.py --repeticoes 5
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import re
import statistics
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from bench_mcp_codemode import Case, _run_case  # noqa: E402
from bench_mcp_notion import _NATIVE_PROMPT, _SERVER, _NativeTools, _write_servers  # noqa: E402

from central_ia.agent_chat import ChatConfig  # noqa: E402
from central_ia.code_mode import ServerCatalog, build_code_mode  # noqa: E402
from central_ia.mcp_client import McpHttpClient, McpServer, read_token_file  # noqa: E402

_LOGGER = logging.getLogger("bench_mcp_cross")
_WORDS = ["zero", "um", "uma", "dois", "duas", "três", "quatro", "cinco", "seis", "sete", "oito"]
_TERMS = ("modelagem", "entidade", "diagrama", "banco", "relacionamento")


def _has_number(answer: str, value: int) -> bool:
    """Número como algarismo isolado ou, de 0 a 8, por extenso."""
    if re.search(rf"(?<!\d){value}(?!\d)", answer):
        return True
    return value < len(_WORDS) and re.search(rf"\b{_WORDS[value]}\b", answer.lower()) is not None


def _lines(text: str) -> list[str]:
    return [line for line in text.splitlines() if " " in line and "nenhum" not in line]


def _cases(catalog: ServerCatalog) -> list[Case]:
    """Casos com a resposta esperada calculada agora, em memória."""
    call = lambda tool, **args: catalog.call(_SERVER, tool, args)  # noqa: E731
    events14 = _lines(call("agenda_proximos", dias=14))
    events7 = _lines(call("agenda_proximos", dias=7))
    titles = [
        line.split(" | ", 1)[1].strip().lower()
        for line in call("notion_buscar", consulta="").splitlines()
        if " | " in line
    ]
    notes = 0
    for term in _TERMS:
        found = [n for n in call("obsidian_buscar", consulta=term).splitlines() if ".md" in n]
        if 1 <= len(found) <= 9:
            notes, chosen = len(found), term
            break
    else:
        raise SystemExit("nenhum termo com 1 a 9 notas no cofre")
    first_time = re.match(r"\d\d/\d\d (\d\d:\d\d) ", events14[0]) if events14 else None
    cases = [
        Case(
            "contagem_agenda",
            "Quantos eventos tenho na agenda nos próximos 14 dias? Responda só o número.",
            lambda r: _has_number(r, len(events14)),
            True,
        ),
        Case(
            "obsidian_e_notion",
            f"Quantas notas do Obsidian mencionam {chosen} e quantas páginas tenho no Notion? "
            "Responda os dois números.",
            lambda r: _has_number(r, notes) and _has_number(r, len(titles)),
            True,
        ),
        Case(
            "notion_e_agenda",
            "Liste os títulos das minhas páginas do Notion e diga quantos eventos tenho na "
            "agenda nos próximos 7 dias.",
            lambda r: all(t in r.lower() for t in titles) and _has_number(r, len(events7)),
            True,
        ),
    ]
    if first_time:
        cases.insert(
            1,
            Case(
                "horario_proximo",
                "A que horas é o meu próximo evento? Responda só HH:MM.",
                lambda r: first_time.group(1) in r,
                True,
            ),
        )
    cases.append(
        Case("sem_ferramenta", "Quanto é 2 + 2? Responda só o número.", lambda r: "4" in r, False)
    )
    return cases


def main(argv: list[str] | None = None) -> int:
    """Roda os dois modos e grava só números."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repeticoes", type=int, default=5)
    parser.add_argument("--saida", default="var/bench-mcp-cross.json")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(message)s")

    config = ChatConfig.from_environment()
    server = McpServer(
        _SERVER,
        os.environ["MCP_URL"].rstrip("/"),
        "Notion, Obsidian, agenda e hora do PC do operador.",
        read_token_file(os.environ["MCP_TOKEN_FILE"]),
    )
    cases = _cases(ServerCatalog([server]))
    code = build_code_mode({**os.environ, "MCP_SERVERS_FILE": _write_servers(server)})
    native = _NativeTools(McpHttpClient(server))
    rows: list[dict[str, Any]] = []
    for mode, runner, prompt in (("codigo", code, None), ("nativo", native, _NATIVE_PROMPT)):
        for case in cases:
            for _ in range(args.repeticoes):
                row = _run_case(case, config, runner, system_prompt=prompt)
                row.pop("resposta", None)
                rows.append({"modo": mode, **row})
    Path(args.saida).parent.mkdir(parents=True, exist_ok=True)
    Path(args.saida).write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    for mode in ("codigo", "nativo"):
        for case in cases:
            mine = [r for r in rows if r["modo"] == mode and r["caso"] == case.name]
            tools = sorted({c for r in mine for c in r["chamadas"]}) or "sem ferramenta"
            _LOGGER.info(
                "%-7s %-18s %d/%d ok | %5.1fs | %6.0f tok entrada | %s",
                mode,
                case.name,
                sum(r["ok"] for r in mine),
                len(mine),
                statistics.mean(r["segundos"] for r in mine),
                statistics.mean(r["tokens_entrada"] for r in mine),
                tools,
            )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
