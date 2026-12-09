"""Webhook HTTP local para receber mensagens da WhatsApp Cloud API."""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Callable, Mapping
from urllib.parse import parse_qs, urlsplit

from central_ia.whatsapp import extract_incoming_messages, verify_webhook_challenge

_MAX_BODY_BYTES = 1_048_576
_LOGGER = logging.getLogger(__name__)


class WebhookApplication:
    """Implementa o contrato do webhook sem depender de um framework web."""

    def __init__(
        self,
        *,
        verify_token: str,
        app_secret: str,
        on_message: Callable[[list[tuple[str, str, str]]], None],
    ) -> None:
        """Cria a aplicação com o token de verificação, o segredo do app e o callback."""
        if not isinstance(verify_token, str) or not verify_token.strip():
            raise ValueError("Token de verificação obrigatório")
        if not isinstance(app_secret, str) or not app_secret.strip():
            raise ValueError("Segredo do app obrigatório")
        self._verify_token = verify_token
        self._app_secret = app_secret.encode("utf-8")
        self._on_message = on_message

    def handle_get(self, query: Mapping[str, str]) -> tuple[int, bytes]:
        """Responde ao desafio de assinatura solicitado pela Meta."""
        try:
            challenge = verify_webhook_challenge(
                query.get("hub.mode", ""),
                query.get("hub.verify_token", ""),
                query.get("hub.challenge", ""),
                self._verify_token,
            )
        except ValueError:
            return 403, b"Forbidden"
        return 200, challenge.encode("utf-8")

    def handle_signed_post(self, body: bytes, signature: str) -> tuple[int, bytes]:
        """Confere `X-Hub-Signature-256` sobre o corpo bruto antes de ler o JSON."""
        expected = "sha256=" + hmac.new(self._app_secret, body, hashlib.sha256).hexdigest()
        if not isinstance(signature, str) or not hmac.compare_digest(
            signature.encode("utf-8"), expected.encode("utf-8")
        ):
            return 403, b"Forbidden"
        try:
            payload = json.loads(body.decode("utf-8"))
        except (UnicodeError, json.JSONDecodeError):
            return 400, b"Bad Request"
        return self.handle_post(payload)

    def handle_post(self, payload: Mapping[str, Any]) -> tuple[int, bytes]:
        """Despacha mensagens válidas e confirma eventos ignorados."""
        if not isinstance(payload, Mapping) or payload.get("object") != "whatsapp_business_account":
            return 400, b"Bad Request"
        messages = extract_incoming_messages(payload)
        if messages:
            self._on_message(messages)
        return 200, b"EVENT_RECEIVED"


def create_http_server(
    host: str,
    port: int,
    application: WebhookApplication,
) -> ThreadingHTTPServer:
    """Cria um servidor local com limite de corpo e respostas constantes."""
    if not isinstance(host, str) or not host.strip():
        raise ValueError("Host obrigatório")
    if not isinstance(port, int) or not 0 <= port <= 65535:
        raise ValueError("Porta inválida")

    class RequestHandler(BaseHTTPRequestHandler):
        """Adapta HTTP para a aplicação do webhook."""

        server_version = "CentralIAWebhook/1.0"

        def do_GET(self) -> None:  # noqa: N802
            """Processa somente GET /webhook."""
            parsed = urlsplit(self.path)
            if parsed.path != "/webhook":
                self._write(404, b"Not Found")
                return
            query = {
                key: values[-1]
                for key, values in parse_qs(parsed.query, keep_blank_values=True).items()
                if values
            }
            status, body = application.handle_get(query)
            self._write(status, body)

        def do_POST(self) -> None:  # noqa: N802
            """Processa somente POST /webhook com JSON limitado e assinado."""
            parsed = urlsplit(self.path)
            if parsed.path != "/webhook":
                self._write(404, b"Not Found")
                return
            raw_length = self.headers.get("Content-Length", "")
            try:
                content_length = int(raw_length)
            except ValueError:
                self._write(400, b"Bad Request")
                return
            if content_length < 0 or content_length > _MAX_BODY_BYTES:
                self._write(413, b"Payload Too Large")
                return
            status, body = application.handle_signed_post(
                self.rfile.read(content_length), self.headers.get("X-Hub-Signature-256", "")
            )
            self._write(status, body)

        def _write(self, status: int, body: bytes) -> None:
            self.send_response(status)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format_string: str, *args: Any) -> None:
            """Registra apenas método e status, sem corpo ou dados pessoais."""
            _LOGGER.info("webhook %s", format_string.split(" ", 1)[0])

    return ThreadingHTTPServer((host, port), RequestHandler)
