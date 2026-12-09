"""Mede o custo fixo (em tokens estimados) que cada pergunta do Chargar paga antes do texto do operador.

Uso: python scripts/medir_prompt.py [--servers ARQUIVO_MCP_JSON]
Sem `--servers` só mede os prompts de sistema; com ele, soma as definições das ferramentas reais
(rode na e5, onde os servidores são alcançáveis). Não imprime segredos nem dados do operador.
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path
from collections.abc import Mapping
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from central_ia.agent_chat import SYSTEM_PROMPT
from central_ia.brief import estimate_tokens
from central_ia.code_mode import (
    CODE_MODE_SYSTEM_PROMPT,
    HYBRID_SYSTEM_PROMPT,
    CodeModeTools,
    HybridTools,
    LocalTool,
    ServerCatalog,
    load_servers,
)
from central_ia.e2_restart import RestartGate

_LOGGER = logging.getLogger(__name__)
_UNAVAILABLE = "indisponível agora"  # marca que `ServerCatalog.describe` usa


def measure(prompt: str, definitions: list[dict[str, Any]]) -> dict[str, int]:
    """Tokens estimados do prompt, das definições de ferramenta e a soma."""
    tools = estimate_tokens(json.dumps(definitions, ensure_ascii=False)) if definitions else 0
    prompt_tokens = estimate_tokens(prompt)
    return {"prompt": prompt_tokens, "tools": tools, "total": prompt_tokens + tools}


def report(
    catalog: ServerCatalog | None, local_tools: Mapping[str, LocalTool] | None = None
) -> list[dict[str, Any]]:
    """Uma linha por modo; `completo` é falso sem catálogo ou com servidor indisponível."""
    complete = catalog is not None and _UNAVAILABLE not in catalog.describe("")
    rows = [{"modo": "conversa", "completo": True, **measure(SYSTEM_PROMPT, [])}]
    for mode, prompt in (("hibrido", HYBRID_SYSTEM_PROMPT), ("codigo", CODE_MODE_SYSTEM_PROMPT)):
        definitions: list[dict[str, Any]] = []
        if catalog is not None:
            tools = (
                HybridTools(catalog, local_tools=local_tools)
                if mode == "hibrido"
                else CodeModeTools(catalog)
            )
            definitions = tools.definitions()
        rows.append({"modo": mode, "completo": complete, **measure(prompt, definitions)})
    return rows


def format_report(rows: list[dict[str, Any]]) -> str:
    """Tabela de texto; linhas incompletas levam o aviso `(parcial)`."""
    lines = [
        f"{r['modo']:9} prompt={r['prompt']:5} ferramentas={r['tools']:5} total={r['total']:5}"
        + ("" if r["completo"] else "  (parcial)")
        for r in rows
    ]
    return "\n".join(lines) + "\n"


def main() -> None:
    """Imprime o custo fixo por modo, com as ferramentas locais de produção (reinício da e2)."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--servers", default=None, help="JSON de servidores MCP (como no Chargar)")
    args = parser.parse_args()
    catalog = None
    if args.servers:
        catalog = ServerCatalog(load_servers({"MCP_SERVERS_FILE": args.servers}))
    local = RestartGate(lambda: "").local_tools()
    sys.stdout.write(format_report(report(catalog, local)))


if __name__ == "__main__":
    logging.basicConfig(level=logging.WARNING)
    main()
