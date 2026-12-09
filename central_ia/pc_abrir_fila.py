"""Abre na tela do dono os pedidos que o MCP `casa` enfileirou (tarefa agendada Interactive).

O MCP roda em S4U, sem área de trabalho; esta parte roda na sessão do dono, revalida cada pedido
(mesmas regras de `arquivos_tools.validar_alvo`) e apaga a fila. Pedido com mais de 120 s é
descartado sem abrir.
"""

from __future__ import annotations

import json
import logging
import os
import time
from collections.abc import Callable
from pathlib import Path

from central_ia import tela
from central_ia.arquivos_tools import PRINT_ID, Recusa, validar_alvo

_LOGGER = logging.getLogger(__name__)
MAX_AGE_S = 120.0


def processar(
    queue: Path,
    open_item: Callable[[str], None],
    now: Callable[[], float] = time.time,
    capture: Callable[[str], None] | None = None,
) -> int:
    """Abre (ou captura a tela para) os pedidos válidos e recentes; devolve quantos atendeu.

    Pedido `{"print": "<id>"}` chama `capture(id)`, que grava `prints/<id>.png` para o MCP ler.
    Toda a fila é apagada.
    """
    abertos = 0
    for pedido in sorted(queue.glob("*.json")):
        try:
            recente = now() - pedido.stat().st_mtime <= MAX_AGE_S
            dados = json.loads(pedido.read_text(encoding="utf-8"))
            if recente and "print" in dados:
                ident = dados["print"]
                if capture is None or not isinstance(ident, str) or not PRINT_ID.fullmatch(ident):
                    raise Recusa("pedido de print inválido")
                capture(ident)
                abertos += 1
            elif recente:
                open_item(validar_alvo(dados.get("alvo")))
                abertos += 1
        except (
            OSError,
            ValueError,
            AttributeError,
            TypeError,
        ) as error:
            reason = str(error) if isinstance(error, Recusa) else type(error).__name__
            _LOGGER.warning("abrir: pedido recusado (%s)", reason)
        finally:
            pedido.unlink(missing_ok=True)
    return abertos


def _capturar(prints: Path) -> Callable[[str], None]:
    """Grava `prints/<id>.png` (temporário e renomeia: o MCP nunca lê um PNG pela metade)."""

    def capture(ident: str) -> None:
        prints.mkdir(parents=True, exist_ok=True)
        tmp = prints / f"{ident}.tmp"
        tmp.write_bytes(tela.capturar())
        tmp.replace(prints / f"{ident}.png")

    return capture


def main() -> None:
    """Ponto de entrada da tarefa "Central IA - Abrir"."""
    queue = Path(os.environ.get("LOCALAPPDATA", ".")) / "central-ia" / "abrir"
    if queue.is_dir():
        capture = _capturar(queue.parent / "prints")
        processar(queue, os.startfile, capture=capture)  # type: ignore[attr-defined]  # só Windows


if __name__ == "__main__":
    main()
