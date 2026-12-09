"""Executa cenários do laboratório de uso contra um llama-server e grava JSONL.

Uso: python scripts/lab_uso_run.py --base-url http://127.0.0.1:8080 --modelo gemma --reps 5
"""

from __future__ import annotations

import argparse
import json
import logging
import tempfile
from pathlib import Path
from typing import Any

from central_ia.agent_chat import ChatClient, ChatConfig
from lab_uso_cenarios import CENARIOS, executar

_LOGGER = logging.getLogger(__name__)


def rodar(
    cliente: Any, nomes: list[str], reps: int, saida: Path, rotulo: str
) -> list[dict[str, Any]]:
    """Roda cada cenário `reps` vezes, acrescenta um registro por execução em `saida`."""
    escolhidos = [c for c in CENARIOS if not nomes or c.nome in nomes]
    registros: list[dict[str, Any]] = []
    saida.parent.mkdir(parents=True, exist_ok=True)
    for cenario in escolhidos:
        for rep in range(reps):
            with tempfile.TemporaryDirectory() as pasta:
                registro = executar(cenario, cliente, Path(pasta))
            registro.update({"modelo": rotulo, "rep": rep})
            registros.append(registro)
            with saida.open("a", encoding="utf-8") as arquivo:
                arquivo.write(json.dumps(registro, ensure_ascii=False) + "\n")
            _LOGGER.info(
                "%s #%d %s %.0fs", cenario.nome, rep, registro["vereditos"], registro["segundos"]
            )
    return registros


def main() -> None:
    """Interface de linha de comando."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:8080")
    parser.add_argument("--modelo", default="gemma")
    parser.add_argument("--reps", type=int, default=5)
    parser.add_argument("--cenarios", nargs="*", default=[])
    parser.add_argument("--saida", type=Path, default=Path("var/lab/uso/resultados.jsonl"))
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    cliente = ChatClient(ChatConfig(args.base_url, "sem-chave", args.modelo), timeout=900.0)
    rodar(cliente, args.cenarios, args.reps, args.saida, args.modelo)


if __name__ == "__main__":
    main()
