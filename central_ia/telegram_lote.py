"""Lote de texto do Telegram: junta mensagens do mesmo chat numa só entrada.

Texto vai para um buffer por chat; cada nova mensagem reinicia a janela. Passada a janela sem
novidade, o lote sai como UMA entrada (linhas na ordem de chegada) e gera uma resposta só.
Foto/documento sem legenda espera a janela e usa o texto vizinho (antes ou depois) de legenda.
Mensagens "imediatas" (comandos, confirmações, áudio, mídia com legenda) nunca entram no lote: antes de passarem,
o lote pendente sai, para a ordem não se inverter.
"""

import logging
import threading
from collections.abc import Callable, Mapping
from typing import Any

_LOGGER = logging.getLogger(__name__)
_MAX_CAPTION_CHARS = 1024  # limite da legenda de mídia no runtime
_MAX_BATCH_CHARS = 8000  # teto do lote: evita esperar sem fim quem digita sem parar


class TextBatcher:
    """Buffer de texto por chat com janela deslizante; `deliver` recebe o lote já unido."""

    def __init__(
        self,
        window: float,
        deliver: Callable[[str, Any, int | None], None],
        *,
        immediate: Callable[[str], bool],
        timer: Callable[[float, Callable[[], None]], Any] = threading.Timer,
        max_chars: int = _MAX_BATCH_CHARS,
    ) -> None:
        self._window = window
        self._deliver = deliver
        self._immediate = immediate
        self._timer = timer
        self._max_chars = max_chars
        # também serializa a entrega: o lote nunca ultrapassa o próximo
        self._lock = threading.Lock()
        self._pending: dict[str, tuple[list[str], int | None, Any]] = {}
        self._held: dict[
            str, tuple[Mapping[str, Any], int | None, Any]
        ] = {}  # foto/doc sem legenda

    @staticmethod
    def _captionless(content: Any) -> bool:
        return (
            isinstance(content, Mapping)
            and ("photo" in content or "document" in content)
            and not str(content.get("caption", "")).strip()
        )

    def submit(self, sender: str, content: Any, message_id: int | None) -> None:
        """Texto vai ao lote; foto/documento sem legenda espera o texto vizinho e o usa de legenda."""
        with self._lock:
            if self._window <= 0 or not (
                isinstance(content, str)
                and not self._immediate(content)
                or self._captionless(content)
            ):
                try:
                    self._flush(sender)
                    self._release_media(sender)
                finally:  # falha no lote nunca descarta a mensagem imediata
                    self._deliver(sender, content, message_id)
                return
            if self._captionless(content):
                self._release_media(sender)
                texts = self._pending.get(sender, ([], None, None))[0]
                caption = "\n".join(texts)
                if texts and len(caption) <= _MAX_CAPTION_CHARS:
                    self._pending.pop(sender)[2].cancel()
                    self._deliver(sender, {**content, "caption": caption}, message_id)
                    return
                self._flush(sender)
                timer = self._timer(self._window, lambda: self._expire_media(sender, timer))
                timer.daemon = True
                self._held[sender] = (content, message_id, timer)
                timer.start()
                return
            held = self._held.get(sender)
            if held is not None:
                if len(content) <= _MAX_CAPTION_CHARS:
                    self._held.pop(sender)[2].cancel()
                    self._deliver(sender, {**held[0], "caption": content}, message_id)
                    return
                self._release_media(sender)
            texts, _, previous = self._pending.get(sender, ([], None, None))
            if previous is not None:
                previous.cancel()
            texts.append(content)
            if sum(map(len, texts)) > self._max_chars:
                self._pending[sender] = (texts, message_id, None)
                self._flush(sender)
                return
            timer = self._timer(self._window, lambda: self._expire(sender, timer))
            timer.daemon = True
            self._pending[sender] = (texts, message_id, timer)
            timer.start()

    def _expire(self, sender: str, timer: Any) -> None:
        with self._lock:
            if self._pending.get(sender, (None, None, None))[2] is timer:  # disparo velho: ignora
                try:
                    self._flush(sender)
                except Exception as error:  # a thread do relógio não tem quem trate
                    _LOGGER.error("falha ao entregar o lote de texto: %s", type(error).__name__)

    def _flush(self, sender: str) -> None:
        texts, message_id, timer = self._pending.pop(sender, ([], None, None))
        if timer is not None:
            timer.cancel()
        if texts:
            self._deliver(sender, "\n".join(texts), message_id)

    def _release_media(self, sender: str) -> None:
        held = self._held.pop(sender, None)
        if held is not None:
            held[2].cancel()
            self._deliver(sender, held[0], held[1])

    def _expire_media(self, sender: str, timer: Any) -> None:
        with self._lock:
            if self._held.get(sender, (None, None, None))[2] is timer:
                try:
                    self._release_media(sender)
                except Exception as error:
                    _LOGGER.error("falha ao entregar a mídia: %s", type(error).__name__)
