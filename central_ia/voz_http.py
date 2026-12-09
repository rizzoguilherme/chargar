"""Servidor HTTP local/Tailscale para comandos de voz ("Ok, Google" no tablet -> Chargar).

Roda dentro do próprio processo do Chargar (`telegram_runtime.py`), compartilhando a mesma fila
da conversa para evitar um segundo consumidor da API `getUpdates` do Telegram (erro 409) e para
serializar turnos com as mensagens de texto do Telegram.

Segurança:
- Escuta apenas no endereço configurado em `CHARGAR_VOICE_HOST` (padrão `127.0.0.1`; na e5, o IP
  da Tailscale) e exige `Authorization: Bearer <token>` validado com `hmac.compare_digest`.
- Nunca confirma escrita (`CONFIRMO ESCRITA`), nunca executa comandos destrutivos com barra
  (`/desligar`, `/enviar`, `/aprovar`) e nunca aprova/reprova GRU (`CONFIRMO`/`REPROVAR`).
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import logging
import re
import threading

from central_ia.mcp_client import McpError, read_token_file

_LOGGER = logging.getLogger(__name__)
_DEFAULT_PORT = 8085
_MAX_BODY_BYTES = 8192
_MAX_TEXT_CHARS = 1000
_FORBIDDEN_VOICE_RE = re.compile(
    r"^\s*(?:CONFIRMO|REPROVAR|CONFIRMO\s+ESCRITA|CANCELAR\s+ESCRITA)\b"
    r"|^\s*(?:\[\d{1,2}:\d{2},|empresa\b|cnpj\b|gru\b)"
    r"|^\s*/(?:desligar|enviar|aprovar|recusar|encerrar|salvar)\b",
    re.IGNORECASE | re.MULTILINE,
)
_REFUSED_VOICE_REPLY = (
    "Confirmações de escrita, comandos sensíveis e GRU só podem ser feitos diretamente no Telegram."
)


def _authorized(header: str | None, token: str) -> bool:
    prefix = "Bearer "
    if header is None or not header.startswith(prefix):
        return False
    return hmac.compare_digest(header[len(prefix) :].encode("utf-8"), token.encode("utf-8"))


def create_voice_server(
    host: str,
    port: int,
    token: str,
    handle_voice: Callable[[str], str],
) -> ThreadingHTTPServer:
    """Cria o servidor HTTP de voz (`POST /voz`) sem iniciar a thread de escuta."""
    if not isinstance(token, str) or len(token.strip()) < 32:
        raise ValueError("token de voz deve ter ao menos 32 caracteres")
    clean_token = token.strip()

    class _VoiceHandler(BaseHTTPRequestHandler):
        server_version = "central-ia-voz"

        def do_POST(self) -> None:  # noqa: N802
            if self.path != "/voz":
                self._send(404, None)
                return
            if not _authorized(self.headers.get("Authorization"), clean_token):
                self._send(401, None)
                return
            length = self._content_length()
            if length is None or length > _MAX_BODY_BYTES:
                self._send(413, None)
                return
            try:
                payload = json.loads(self.rfile.read(length).decode("utf-8"))
            except (UnicodeError, json.JSONDecodeError):
                self._send(400, None)
                return
            if not isinstance(payload, dict):
                self._send(400, None)
                return
            text = payload.get("text")
            if not isinstance(text, str) or not text.strip() or len(text.strip()) > _MAX_TEXT_CHARS:
                self._send(400, None)
                return
            cleaned = text.strip()
            if _FORBIDDEN_VOICE_RE.search(cleaned):
                self._send(200, {"ok": False, "reply": _REFUSED_VOICE_REPLY})
                return
            try:
                reply = handle_voice(cleaned)
            except Exception as error:
                _LOGGER.warning("falha ao processar comando de voz HTTP: %s", type(error).__name__)
                self._send(
                    200,
                    {
                        "ok": False,
                        "reply": "Não consegui processar o comando de voz agora, senhor.",
                    },
                )
                return
            self._send(200, {"ok": True, "reply": reply})

        def _content_length(self) -> int | None:
            try:
                length = int(self.headers.get("Content-Length", ""))
            except ValueError:
                return None
            return length if length > 0 else None

        def _send(self, status: int, payload: dict[str, object] | None) -> None:
            raw = (
                b"" if payload is None else json.dumps(payload, ensure_ascii=False).encode("utf-8")
            )
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            if raw:
                self.wfile.write(raw)

        def log_message(self, format: str, *args: object) -> None:
            _LOGGER.debug("voz_http %s", format % args)

    return ThreadingHTTPServer((host, port), _VoiceHandler)


def start_voice_server_from_env(
    values: Mapping[str, str],
    handle_voice: Callable[[str], str],
) -> ThreadingHTTPServer | None:
    """Inicia o servidor de voz em thread daemon se `CHARGAR_VOICE_TOKEN_FILE` estiver definido."""
    token_file = values.get("CHARGAR_VOICE_TOKEN_FILE", "").strip()
    if not token_file:
        return None
    try:
        token = read_token_file(token_file)
        host = values.get("CHARGAR_VOICE_HOST", "127.0.0.1").strip() or "127.0.0.1"
        raw_port = values.get("CHARGAR_VOICE_PORT", str(_DEFAULT_PORT)).strip()
        if not raw_port.isdigit() or not 0 <= int(raw_port) < 65536:
            raise ValueError("CHARGAR_VOICE_PORT inválida")
        server = create_voice_server(host, int(raw_port), token, handle_voice)
    except (McpError, ValueError, OSError) as error:
        _LOGGER.warning("servidor HTTP de voz desligado: %s", error)
        return None
    threading.Thread(target=server.serve_forever, name="chargar-voz-http", daemon=True).start()
    _LOGGER.info("servidor HTTP de voz ouvindo em %s:%s", *server.server_address[:2])
    return server
