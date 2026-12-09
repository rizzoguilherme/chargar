"""Filtro do canal janela: o que a janela do Chargar pode pedir e o que só vai pelo Telegram."""

from __future__ import annotations

from collections.abc import Callable

from central_ia.e2_restart import _is_request as _is_e2_restart_request
from central_ia.pc_wake import _REQUEST_PHRASES

_REFUSED = "Este comando só funciona pelo Telegram."
_GRU_REFUSED = "GRU só pelo Telegram."
_WINDOW_COMMANDS = frozenset({"/contexto", "/zerar"})


def window_refusal(text: str, *, is_gru: Callable[[str], bool]) -> str | None:
    """Devolve o texto fixo de recusa para um pedido da janela, ou `None` se ele é permitido.

    A janela aceita texto livre, `/contexto` e `/zerar`. GRU tem texto próprio, para que CPF e
    CNPJ nunca apareçam na tela. `is_gru` vem do runtime, para evitar importação circular.
    """
    stripped = text.strip()
    if stripped.startswith("/"):
        return None if stripped.lower() in _WINDOW_COMMANDS else _REFUSED
    if is_gru(stripped):
        return _GRU_REFUSED
    if stripped.lower() in _REQUEST_PHRASES or _is_e2_restart_request(stripped):
        return _REFUSED
    return None
