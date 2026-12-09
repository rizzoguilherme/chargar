"""Monta e executa o runtime local da integração GRU com WhatsApp."""

from __future__ import annotations

import logging
import os
import re
from collections import OrderedDict
from pathlib import Path
from threading import Lock
from typing import Mapping

from central_ia.gru_browser import generate_prepared_pdfs
from central_ia.whatsapp import WhatsAppClient, WhatsAppConfig, WhatsAppError
from central_ia.whatsapp_gru import GruWhatsAppService
from central_ia.whatsapp_server import WebhookApplication, create_http_server

_LOGGER = logging.getLogger(__name__)
_ENV_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_MAX_RECENT_MESSAGES = 4096


def load_dotenv(path: Path = Path(".env")) -> None:
    """Carrega pares simples de um `.env` sem sobrescrever o ambiente atual."""
    if not isinstance(path, Path):
        raise ValueError("Caminho do .env inválido")
    if not path.exists():
        return
    if path.is_dir():
        files = [candidate for candidate in path.iterdir() if candidate.is_file()]
        if len(files) != 1:
            raise ValueError("Diretório do .env deve conter um único arquivo")
        path = files[0]
    for line_number, raw_line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if "=" not in line:
            raise ValueError(f"Linha inválida no .env: {line_number}")
        name, value = line.split("=", 1)
        name, value = name.strip(), value.strip()
        if not _ENV_NAME.fullmatch(name):
            raise ValueError(f"Nome de variável inválido no .env: linha {line_number}")
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {'"', "'"}:
            value = value[1:-1]
        os.environ.setdefault(name, value)


def build_application(environ: Mapping[str, str] | None = None) -> WebhookApplication:
    """Cria o webhook com cliente Meta, geração de PDF e conferência humana."""
    values = environ if environ is not None else os.environ
    config = WhatsAppConfig.from_environment(values)
    verify_token = _required(values, "WHATSAPP_VERIFY_TOKEN")
    app_secret = _required(values, "WHATSAPP_APP_SECRET")
    review_recipient = _required(values, "WHATSAPP_REVIEW_RECIPIENT")
    output_dir = Path(values.get("GRU_OUTPUT_DIR", "var/whatsapp-gru"))
    client = WhatsAppClient(config)

    def send_document(recipient: str, path: Path) -> None:
        media_id = client.upload_document(path)
        client.send_document(recipient, media_id, filename=path.name)

    service = GruWhatsAppService(
        review_recipient=review_recipient,
        generate_pdfs=lambda prepared: generate_prepared_pdfs(prepared, output_dir),
        send_text=client.send_text,
        send_document=send_document,
    )
    # shortcut: IDs só em memória; persistir antes de garantir deduplicação após reinícios.
    seen: OrderedDict[tuple[str, str], None] = OrderedDict()
    message_lock = Lock()

    def on_messages(messages: list[tuple[str, str, str]]) -> None:
        _LOGGER.info("webhook com %d mensagem(ns) de texto", len(messages))
        for sender, message_id, body in messages:
            with message_lock:
                key = (sender, message_id)
                if key in seen:
                    continue
                # Marcar antes de efeitos externos evita repetir um envio de resultado incerto.
                seen[key] = None
                if len(seen) > _MAX_RECENT_MESSAGES:
                    seen.popitem(last=False)
                _LOGGER.info(
                    "processando mensagem de texto com %d bytes", len(body.encode("utf-8"))
                )
                try:
                    service.handle_message(sender, body)
                except WhatsAppError as error:
                    _LOGGER.error("falha na Cloud API: codigo_meta=%s", error.api_code)
                except Exception as error:
                    _LOGGER.error(
                        "falha não tratada ao processar mensagem de texto: %s",
                        type(error).__name__,
                    )

    return WebhookApplication(
        verify_token=verify_token, app_secret=app_secret, on_message=on_messages
    )


def run() -> None:
    """Carrega `.env` e mantém o servidor local ouvindo em `/webhook`."""
    load_dotenv()
    values = os.environ
    application = build_application(values)
    host = values.get("WHATSAPP_HOST", "127.0.0.1")
    port = _port(values.get("WHATSAPP_PORT", "8080"))
    server = create_http_server(host, port, application)
    _LOGGER.info("Webhook WhatsApp ouvindo em %s:%s", host, port)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        _LOGGER.info("Webhook WhatsApp encerrado")
    finally:
        server.server_close()


def _required(values: Mapping[str, str], name: str) -> str:
    value = values.get(name, "").strip()
    if not value:
        raise ValueError(f"{name} é obrigatório")
    return value


def _port(value: str) -> int:
    try:
        port = int(value)
    except (TypeError, ValueError) as error:
        raise ValueError("WHATSAPP_PORT inválida") from error
    if not 0 <= port <= 65535:
        raise ValueError("WHATSAPP_PORT inválida")
    return port


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    run()
