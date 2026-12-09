"""Tarefas que pedem muitas chamadas e contas: onde o modo de código deveria ganhar.

Cada pergunta exige ler várias notas ou páginas e calcular (somar palavras, contar ocorrências).
No modo direto o modelo recebe o texto todo no contexto e conta de cabeça, com o limite de rodadas;
no modo de código um script lê e calcula, e só o resultado volta. As respostas esperadas vêm das
mesmas ferramentas, em memória; o JSON de saída tem só números e nomes de ferramenta.
Rodar no WSL/Linux, com `MCP_URL`, `MCP_TOKEN_FILE` e `OMNIROUTE_*` (ver `bench_mcp_cross.py`).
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
from bench_mcp_cross import _has_number  # noqa: E402
from bench_mcp_notion import _NATIVE_PROMPT, _SERVER, _NativeTools, _write_servers  # noqa: E402

from central_ia.agent_chat import ChatConfig  # noqa: E402
from central_ia.code_mode import ServerCatalog, build_code_mode  # noqa: E402
from central_ia.mcp_client import McpHttpClient, McpServer, read_token_file  # noqa: E402

_LOGGER = logging.getLogger("bench_mcp_muitas")


def _plain(answer: str) -> str:
    """Tira separador de milhar (1.234 ou 1 234) para comparar números."""
    return re.sub(r"(?<=\d)[. ](?=\d{3}\b)", "", answer)


def _cases(catalog: ServerCatalog) -> list[Case]:
    """Casos com a resposta calculada agora, lendo as próprias notas e páginas."""

    def call(tool: str, **args: str) -> str:
        return catalog.call(_SERVER, tool, args)

    def notes(term: str) -> dict[str, str]:
        paths = [
            p for p in call("obsidian_buscar", consulta=term).splitlines() if p.endswith(".md")
        ]
        return {p: call("obsidian_ler", caminho=p) for p in paths}

    words_term = "diagrama"
    words_total = sum(len(text.split()) for text in notes(words_term).values())
    count_term = "entidade"
    counts = {p: t.lower().count(count_term) for p, t in notes(count_term).items()}
    best = max(counts.values())
    winners = [Path(p).stem.lower() for p, n in counts.items() if n == best]
    pages = [
        line.split(" | ", 1)[0].strip()
        for line in call("notion_buscar", consulta="").splitlines()
        if " | " in line
    ]
    lines_total = sum(len(call("notion_ler_pagina", id=p).splitlines()) for p in pages)
    return [
        Case(
            "soma_palavras",
            f"Some o total de palavras (separadas por espaço) das notas do Obsidian que mencionam "
            f"{words_term}. Responda só o número.",
            lambda r: _has_number(_plain(r), words_total),
            True,
        ),
        Case(
            "mais_ocorrencias",
            f"Entre as notas do Obsidian que mencionam {count_term}, em qual a palavra "
            f"{count_term} aparece mais vezes? Responda só o nome da nota.",
            lambda r: any(w in r.lower() for w in winners),
            True,
        ),
        Case(
            "linhas_notion",
            "Quantas linhas de texto têm, no total, as minhas páginas do Notion? Responda só "
            "o número.",
            lambda r: _has_number(_plain(r), lines_total),
            True,
        ),
        Case("sem_ferramenta", "Quanto é 2 + 2? Responda só o número.", lambda r: "4" in r, False),
    ]


def main(argv: list[str] | None = None) -> int:
    """Roda os dois modos e grava só números."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repeticoes", type=int, default=5)
    parser.add_argument("--saida", default="var/bench-mcp-muitas.json")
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
            errors = sum(bool(r["erro"]) for r in mine)
            _LOGGER.info(
                "%-7s %-17s %d/%d ok (%d erro) | %5.1fs | %6.0f tok entrada | %s",
                mode,
                case.name,
                sum(r["ok"] for r in mine),
                len(mine),
                errors,
                statistics.mean(r["segundos"] for r in mine),
                statistics.mean(r["tokens_entrada"] for r in mine),
                sorted({c for r in mine for c in r["chamadas"]}) or "sem ferramenta",
            )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
