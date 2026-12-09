"""Gateway local: bot Telegram em polling e servidor WebSocket do avatar no mesmo processo."""

from __future__ import annotations

import logging
import os
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path
from typing import Mapping

from central_ia.avatar_ws import AvatarHub, create_avatar_server
from central_ia.telegram import TelegramPoller
from central_ia.telegram_runtime import build_poller
from central_ia.whatsapp_runtime import load_dotenv

_LOGGER = logging.getLogger(__name__)
_ENV_FILE = Path(".env/telegram.txt")
_DEFAULT_PORT = 8765


def build_gateway(
    environ: Mapping[str, str] | None = None,
) -> tuple[TelegramPoller, ThreadingHTTPServer | None]:
    """Monta o poller e, se `AVATAR_TOKEN` existir, o servidor do avatar.

    Variáveis: `AVATAR_TOKEN` (mínimo de 16 caracteres), `AVATAR_HOST` (padrão 127.0.0.1) e
    `AVATAR_PORT` (padrão 8765). Sem `AVATAR_TOKEN`, só o Telegram roda.
    """
    values = environ if environ is not None else os.environ
    avatar_secret = values.get("AVATAR_TOKEN", "").strip()
    if not avatar_secret:
        return build_poller(values), None
    hub = AvatarHub()
    host = values.get("AVATAR_HOST", "127.0.0.1").strip() or "127.0.0.1"
    server = create_avatar_server(host, _port(values.get("AVATAR_PORT")), hub, avatar_secret)
    return build_poller(values, on_speak=hub.speak), server


def run() -> None:
    """Carrega `.env/telegram.txt` e roda o avatar (se configurado) e o polling até Ctrl+C."""
    load_dotenv(_ENV_FILE)
    poller, server = build_gateway()
    if server is not None:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        _LOGGER.info("Avatar WebSocket ouvindo em %s:%s", *server.server_address[:2])
    else:
        _LOGGER.info("AVATAR_TOKEN ausente; avatar desativado")
    _LOGGER.info("Bot Telegram em polling; aguardando mensagens do dono")
    try:
        poller.run_forever(lambda: False)
    except KeyboardInterrupt:
        _LOGGER.info("Gateway encerrado")
    finally:
        if server is not None:
            server.shutdown()
            server.server_close()


def _port(value: str | None) -> int:
    try:
        port = int(value) if value is not None and value.strip() else _DEFAULT_PORT
    except ValueError as error:
        raise ValueError("AVATAR_PORT inválida") from error
    if not 0 <= port <= 65535:
        raise ValueError("AVATAR_PORT inválida")
    return port


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    run()
