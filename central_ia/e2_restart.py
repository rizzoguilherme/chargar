"""Reinício do trabalhador da GRU na e2, só depois da confirmação do operador pelo Telegram.

O modelo apenas **pede** (ferramenta local `e2_reiniciar`): quem avisa o operador é este código,
não o modelo, então o aviso não pode ser forjado. A confirmação (`REINICIAR` ou `CANCELAR`) chega
como mensagem do operador e é tratada antes de a conversa chegar ao modelo, que não consegue
confirmar por conta própria. O pedido vale por 5 minutos, só há um por vez, e depois de um
reinício há um intervalo antes de aceitar outro (conteúdo malicioso não deve gerar pedidos em série).
"""

from __future__ import annotations

import logging
import re
import threading
import time
from collections.abc import Callable
from typing import Any

from central_ia.code_mode import LocalTool

_LOGGER = logging.getLogger(__name__)
_TTL_SECONDS = 300.0
_COOLDOWN_SECONDS = 120.0
_SENT = (
    "Pedido enviado ao operador, que precisa confirmar pelo Telegram. "
    "Nada foi reiniciado ainda; diga isso na resposta."
)
_CONFIRM = "REINICIAR"
_CANCEL = "CANCELAR"
# Pedido curto do operador que abre o pedido sem passar pelo modelo (que chama a ferramenta de
# forma inconsistente): "reiniciar/reinicie/reinicio [a|o] [trabalhador da|na|de] e2|gru".
_REQUEST_PHRASE = re.compile(
    r"reinici(?:ar|e|o)(?: (?:a|o))?(?: trabalhador (?:da|na|de))? (?:e2|gru)"
)


_COMMAND_VERB = re.compile(r"\b(use|usar|chame|chamar|pe[cç]a|pedir|execute|rode)\b")


def _is_request(text: str) -> bool:
    """Frase exata do operador ou comando que cita a ferramenta `e2_reiniciar`; só citá-la não basta."""
    cleaned = text.strip().lower().rstrip(".!? ")
    cleaned = re.sub(r",? por favor$", "", cleaned)
    if _REQUEST_PHRASE.fullmatch(re.sub(r"\s+", " ", cleaned)):
        return True
    return "e2_reiniciar" in cleaned and bool(_COMMAND_VERB.search(cleaned))


class RestartGate:
    """Guarda um pedido pendente e só chama `restart` quando o operador confirma."""

    def __init__(
        self,
        restart: Callable[[], str],
        *,
        ttl: float = _TTL_SECONDS,
        cooldown: float = _COOLDOWN_SECONDS,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        """`restart` executa o reinício de fato e devolve um texto curto com o resultado."""
        self._restart = restart
        self._ttl = ttl
        self._cooldown = cooldown
        self._clock = clock
        self._notify: Callable[[str], None] | None = None
        self._expires: float | None = None
        self._blocked_until = 0.0
        self._lock = threading.Lock()

    def bind(self, notify: Callable[[str], None]) -> None:
        """Define como avisar o operador (enviar texto a ele); sem isso nenhum pedido é aceito."""
        self._notify = notify

    def local_tools(self) -> dict[str, LocalTool]:
        """A única ferramenta que o modelo vê: pedir o reinício, sem executá-lo."""
        return {
            "e2_reiniciar": (
                "Pede ao operador permissão para reiniciar o trabalhador da GRU na e2. Só reinicia "
                "depois que o operador confirmar pelo Telegram; use quando o trabalhador estiver "
                "parado ou travado, nunca por iniciativa própria.",
                {"type": "object", "properties": {}},
                self.request,
            )
        }

    def request(self, arguments: dict[str, Any]) -> str:
        """Registra o pedido e avisa o operador; nunca reinicia nada."""
        del arguments
        now = self._clock()
        with self._lock:
            if self._notify is None:
                return "Reinício indisponível agora."
            if now < self._blocked_until:
                return "Houve um reinício há pouco; aguarde alguns minutos antes de pedir outro."
            if self._expires is not None and now < self._expires:
                return "Já existe um pedido aguardando a confirmação do operador."
            self._expires = now + self._ttl
            notify = self._notify
        try:
            notify(
                "O assistente pediu para reiniciar o trabalhador da GRU na e2. "
                f"Responda {_CONFIRM} para confirmar ou {_CANCEL} para recusar. "
                f"O pedido vale por {int(self._ttl // 60)} minutos."
            )
        except Exception as error:  # falha de envio não pode deixar um pedido que ninguém viu
            _LOGGER.warning("falha ao avisar o operador do pedido: %s", type(error).__name__)
            with self._lock:
                self._expires = None
            return "Não consegui avisar o operador; nada foi reiniciado."
        return _SENT

    def handle_reply(self, text: str) -> str | None:
        """Texto para o operador se for `REINICIAR`, `CANCELAR` ou um pedido por frase; senão `None`."""
        if _is_request(text):
            answer = self.request({})
            return "Pedido registrado." if answer == _SENT else answer
        word = text.strip().upper()
        if word not in {_CONFIRM, _CANCEL}:
            return None
        now = self._clock()
        with self._lock:
            pending = self._expires is not None and now < self._expires
            self._expires = None
            if not pending:
                return "Não há pedido de reinício pendente (ou ele expirou)."
            if word == _CANCEL:
                return "Pedido de reinício cancelado."
            self._blocked_until = now + self._cooldown
        _LOGGER.info("reinício do trabalhador da GRU confirmado pelo operador")
        return f"Reinício do trabalhador da GRU: {self._restart()}"
