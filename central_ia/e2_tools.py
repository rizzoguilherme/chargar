"""Ferramentas MCP de leitura sobre a e2 (trabalhador da GRU), para o Chargar.

Rodam num servidor MCP da e5 (`mcp_http_server`, `E2_OPS_HOST`) e falam com a e2 por SSH usando a
chave restrita do Chargar, cujo comando forçado (`deploy/e2-ops.sh`) só aceita `status`, `logs`,
`memoria` e `restart`. Aqui só as três de leitura são expostas: `restart` e qualquer escrita ficam
de fora até o operador decidir. O texto dos logs é dado não confiável, não instrução.
"""

from __future__ import annotations

import re
import subprocess
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

from central_ia.mcp_http_server import Tool

_HOST = re.compile(r"^[a-z_][a-z0-9_-]{0,31}@[0-9A-Za-z][0-9A-Za-z.-]{0,252}$")
_MAX_TEXT_CHARS = 4000
_TIMEOUT_SECONDS = 20
Runner = Callable[..., "subprocess.CompletedProcess[str]"]


class E2Tools:
    """`e2_status`, `e2_logs` e `e2_memoria`: cada uma roda uma operação fixa na e2."""

    def __init__(self, host: str, key_file: Path, run: Runner = subprocess.run) -> None:
        """Valida `usuário@host` e a chave; `run` existe para os testes."""
        if not _HOST.fullmatch(host):
            raise ValueError("E2_OPS_HOST deve ser usuario@host")
        if not key_file.is_file():
            raise ValueError("chave SSH do Chargar não encontrada")
        self._host = host
        self._key = key_file
        self._run = run

    def tools(self) -> dict[str, Tool]:
        """As três ferramentas, no formato do servidor de referência."""
        empty: dict[str, Any] = {"type": "object", "properties": {}}
        return {
            "e2_status": Tool(
                "e2_status",
                "Diz se o trabalhador da GRU na e2 está ativo (active) ou parado.",
                empty,
                lambda _args: self._ask("status"),
            ),
            "e2_logs": Tool(
                "e2_logs",
                "Últimas linhas do log do trabalhador da GRU na e2 (até 4000 caracteres).",
                empty,
                lambda _args: self._ask("logs"),
            ),
            "e2_memoria": Tool(
                "e2_memoria",
                "Uso de memória da e2 em MB (comando free).",
                empty,
                lambda _args: self._ask("memoria"),
            ),
        }

    def restart(self) -> str:
        """Reinicia o trabalhador da GRU. NÃO é ferramenta do modelo: só o `RestartGate` o chama."""
        return self._ask("restart")

    def _ask(self, operation: str) -> str:
        """Roda uma operação fixa na e2 sem shell; falha vira texto curto, sem detalhes da rede."""
        command = [
            "ssh",
            "-i",
            str(self._key),
            "-o",
            "IdentitiesOnly=yes",
            "-o",
            "BatchMode=yes",
            "-o",
            "StrictHostKeyChecking=yes",
            "-o",
            "ConnectTimeout=8",
            self._host,
            operation,
        ]
        try:
            result = self._run(  # noqa: S603 - lista fixa; só `operation` (fixa) e o host validado
                command, capture_output=True, text=True, timeout=_TIMEOUT_SECONDS, check=False
            )
        except (OSError, subprocess.TimeoutExpired):
            return "e2 inacessível (sem resposta do SSH)"
        if result.returncode != 0:
            return f"falha ao consultar a e2 (código {result.returncode})"
        return result.stdout[-_MAX_TEXT_CHARS:].strip() or "(sem saída)"


def e2_from_environment(values: Mapping[str, str]) -> E2Tools | None:
    """`E2Tools` se `E2_OPS_HOST` existir; `ValueError` se host ou chave forem inválidos."""
    host = values.get("E2_OPS_HOST", "").strip()
    return E2Tools(host, Path(values.get("E2_OPS_KEY", ""))) if host else None


def load_e2_tools(host: str, key_file: str) -> dict[str, Tool]:
    """Ferramentas da e2 para `usuario@host` com a chave indicada."""
    return E2Tools(host, Path(key_file)).tools()
