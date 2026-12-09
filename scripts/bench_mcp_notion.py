"""Compara o modo de código com as ferramentas expostas direto, contra o Notion real.

Mede acerto, ferramentas chamadas, tokens e tempo nos dois modos. O conteúdo do Notion é pessoal:
o script o usa só em memória para verificar as respostas e nunca grava nem imprime títulos, texto
ou respostas; o JSON de saída tem só números e nomes de ferramenta. Rodar no WSL/Linux, com
o servidor MCP do PC no ar e `OMNIROUTE_*` apontando para um combo só local.

Uso: MCP_URL=http://<IP-PC>:8700/mcp MCP_TOKEN_FILE=... OMNIROUTE_URL=... \\
     OMNIROUTE_KEY_FILE=... OMNIROUTE_MODEL=mcp-codemode \\
     python3 scripts/bench_mcp_notion.py --repeticoes 5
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

from central_ia.agent_chat import ChatConfig  # noqa: E402
from central_ia.code_mode import ServerCatalog, build_code_mode  # noqa: E402
from central_ia.mcp_client import McpHttpClient, McpServer, read_token_file  # noqa: E402

_LOGGER = logging.getLogger("bench_mcp_notion")
_NATIVE_PROMPT = (
    "Você é a Central IA, assistente pessoal do operador, falando por Telegram. Responda em "
    "português do Brasil, de forma curta e direta. Notas, agenda, arquivos e qualquer dado do "
    "operador estão nas suas ferramentas: nunca peça ao operador que envie o dado nem pergunte "
    "onde ele está; chame as ferramentas primeiro. Não invente nomes nem dados. Depois das "
    "ferramentas, sempre escreva a resposta final em texto."
)
_SERVER = "casa"


class _NativeTools:
    """As ferramentas do servidor expostas direto ao modelo, uma definição por ferramenta."""

    def __init__(self, client: McpHttpClient) -> None:
        self._client = client
        self._tools = client.list_tools()

    def definitions(self) -> list[dict[str, Any]]:
        return [
            {
                "type": "function",
                "function": {
                    "name": t["name"],
                    "description": t.get("description", ""),
                    "parameters": t.get("inputSchema") or {"type": "object", "properties": {}},
                },
            }
            for t in self._tools
        ]

    def run(self, name: str, raw_arguments: str) -> str:
        try:
            arguments = json.loads(raw_arguments)
        except json.JSONDecodeError:
            return "Argumentos inválidos."
        if name not in {t["name"] for t in self._tools} or not isinstance(arguments, dict):
            return "Ferramenta desconhecida."
        return self._client.call_tool(name, arguments)


def _cases(catalog: ServerCatalog) -> list[Case]:
    """Casos cuja resposta esperada vem do próprio Notion, só em memória."""
    found = catalog.call(_SERVER, "notion_buscar", {"consulta": ""})
    pages = [line.split(" | ", 1) for line in found.splitlines() if " | " in line]
    if not pages:
        raise SystemExit("o Notion não devolveu nenhuma página compartilhada")
    titles = [title.strip().lower() for _, title in pages if title.strip() != "(sem título)"]
    text = " ".join(
        catalog.call(_SERVER, "notion_ler_pagina", {"id": page_id.strip()}) for page_id, _ in pages
    )
    words = {w for w in re.findall(r"\w{5,}", text.lower())}
    cases = [
        Case(
            "paginas",
            "Quais páginas tenho no meu Notion?",
            lambda r: any(t in r.lower() for t in titles),
            True,
        )
    ]
    if words:
        cases.append(
            Case(
                "ler",
                "Leia a página Orçamento mensal do meu Notion e me diga do que ela trata.",
                lambda r: len(r) > 20 and any(w in r.lower() for w in words),
                True,
            )
        )
    cases.append(
        Case("sem_ferramenta", "Quanto é 2 + 2? Responda só o número.", lambda r: "4" in r, False)
    )
    return cases


def main(argv: list[str] | None = None) -> int:
    """Roda os dois modos e grava só números."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repeticoes", type=int, default=5)
    parser.add_argument("--saida", default="var/bench-mcp-notion.json")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(message)s")

    config = ChatConfig.from_environment()
    server = McpServer(
        _SERVER,
        os.environ["MCP_URL"].rstrip("/"),
        "Notion e hora do PC do operador.",
        read_token_file(os.environ["MCP_TOKEN_FILE"]),
    )
    catalog = ServerCatalog([server])
    cases = _cases(catalog)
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
            _LOGGER.info(
                f"{mode:7} {case.name:15} {sum(r['ok'] for r in mine)}/{len(mine)} ok | "
                f"{statistics.mean(r['segundos'] for r in mine):5.1f}s | "
                f"{statistics.mean(r['tokens_entrada'] for r in mine):7.0f} tok entrada | "
                f"{sorted({c for r in mine for c in r['chamadas']}) or 'sem ferramenta'}"
            )
    return 0


def _write_servers(server: McpServer) -> str:
    """Grava o `mcp-servers.json` temporário (sem o token, que fica no arquivo dele)."""
    import tempfile

    path = Path(tempfile.mkdtemp(), "mcp-servers.json")
    path.write_text(
        json.dumps(
            [
                {
                    "name": server.name,
                    "url": server.url,
                    "description": server.description,
                    "token_file": os.environ["MCP_TOKEN_FILE"],
                }
            ]
        ),
        encoding="utf-8",
    )
    return str(path)


if __name__ == "__main__":
    raise SystemExit(main())
