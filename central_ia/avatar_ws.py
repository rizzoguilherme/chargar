"""Servidor WebSocket mínimo (RFC 6455, só biblioteca padrão) do avatar e da janela do Chargar.

O cliente conecta em `/ws/avatar` e autentica com o primeiro frame de texto
`{"type": "auth", "token": "..."}`; o token nunca vai na URL. Depois disso o servidor envia
eventos JSON (`speak`, `state`, `card`, `decided`, `error`). Do cliente chegam `say` (texto
livre) e `decision` (aprovar ou recusar um cartão), entregues aos callbacks. Frames do
cliente são limitados e fragmentação não é suportada.
"""

from __future__ import annotations

import base64
import binascii
import contextlib
import hashlib
import hmac
import json
import logging
import select
import struct
import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import urlsplit

_LOGGER = logging.getLogger(__name__)
_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
_OP_TEXT, _OP_CLOSE, _OP_PING, _OP_PONG = 0x1, 0x8, 0x9, 0xA
_MAX_SAY_CHARS = 2000
_MAX_CLIENT_PAYLOAD = 4 * _MAX_SAY_CHARS + 256  # UTF-8 de quatro bytes e envelope JSON.
_SAY_INTERVAL_SECONDS = 1.0
_MAX_SPEAK_CHARS = 1000
_QUEUE_SIZE = 20
_QUEUE_SECONDS = 600.0
_MIN_TOKEN_CHARS = 16
_PATH = "/ws/avatar"
_JANELA_CSP = (
    "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
    "connect-src ws: wss:; img-src data:; base-uri 'none'; frame-ancestors 'none'"
)
_PAGE_CSP = (
    "default-src 'none'; script-src 'unsafe-inline' https://cdn.jsdelivr.net; "
    "style-src 'unsafe-inline'; connect-src ws: wss:; img-src data:; base-uri 'none'; "
    "frame-ancestors 'none'"
)
# `/` é a janela do Chargar (sem CDN); `/avatar` mantém o avatar 3D antigo.
_PAGES = {
    "/": ("janela_client.html", _JANELA_CSP),
    "/avatar": ("avatar_client.html", _PAGE_CSP),
}
_KEEPALIVE_SECONDS = 30.0
_FRAME_SECONDS = 10.0
_SEND_SECONDS = 5.0
EMOTIONS = frozenset({"neutral", "happy", "sad", "angry", "surprised", "thinking"})


class WebSocketError(Exception):
    """Violação do protocolo; `code` é o código de fechamento a enviar ao cliente."""

    def __init__(self, code: int) -> None:
        """Guarda o código de fechamento do WebSocket."""
        super().__init__(f"websocket {code}")
        self.code = code


def accept_key(client_key: str) -> str:
    """Calcula `Sec-WebSocket-Accept` a partir de `Sec-WebSocket-Key`."""
    # SHA1 é obrigatório no handshake do WebSocket (RFC 6455); não é uso criptográfico.
    # nosemgrep: python.lang.security.insecure-hash-algorithms.insecure-hash-algorithm-sha1
    digest = hashlib.sha1((client_key + _GUID).encode("ascii"), usedforsecurity=False).digest()
    return base64.b64encode(digest).decode("ascii")


def encode_frame(opcode: int, payload: bytes = b"") -> bytes:
    """Monta um frame final do servidor (sem máscara)."""
    length = len(payload)
    head = bytes([0x80 | opcode])
    if length < 126:
        head += bytes([length])
    elif length < 65536:
        head += bytes([126]) + struct.pack(">H", length)
    else:
        head += bytes([127]) + struct.pack(">Q", length)
    return head + payload


_READY_FRAME = encode_frame(_OP_TEXT, b'{"type":"ready"}')


def read_frame(rfile: Any) -> tuple[int, bytes]:
    """Lê um frame do cliente, exigindo máscara, frame único e carga pequena."""
    first, second = _read_exact(rfile, 2)
    opcode, length = first & 0x0F, second & 0x7F
    if first & 0x70 or not first & 0x80:
        raise WebSocketError(1002 if first & 0x70 else 1003)
    if not second & 0x80:
        raise WebSocketError(1002)
    if length == 126:
        length = struct.unpack(">H", _read_exact(rfile, 2))[0]
    elif length == 127:
        length = struct.unpack(">Q", _read_exact(rfile, 8))[0]
    if opcode >= 0x8 and length > 125:
        raise WebSocketError(1002)
    if length > _MAX_CLIENT_PAYLOAD:
        raise WebSocketError(1009)
    mask = _read_exact(rfile, 4)
    data = _read_exact(rfile, length)
    return opcode, bytes(byte ^ mask[index % 4] for index, byte in enumerate(data))


def _read_exact(rfile: Any, size: int) -> bytes:
    data = rfile.read(size) if size else b""
    if len(data) != size:
        raise ConnectionError("conexão encerrada")
    return data


class _Connection:
    """Conexão autenticada; serializa as escritas no socket."""

    def __init__(self, sock: Any) -> None:
        self._sock = sock
        self._lock = threading.Lock()

    def send(self, frame: bytes) -> None:
        """Envia um frame inteiro sem intercalar com outras escritas."""
        with self._lock:
            self._sock.sendall(frame)

    def close_socket(self) -> None:
        """Fecha o socket, ignorando erros."""
        with contextlib.suppress(OSError):
            self._sock.close()


class AvatarHub:
    """Conjunto de janelas conectadas e difusão dos eventos.

    Sem nenhuma janela conectada, os eventos ficam numa fila curta e são entregues na próxima
    autenticação, se tiverem menos de 600 segundos.
    """

    def __init__(
        self, max_clients: int = 4, *, clock: Callable[[], float] = time.monotonic
    ) -> None:
        """Cria o hub com limite de conexões simultâneas e relógio para a fila."""
        self._max_clients = max_clients
        self._clock = clock
        self._clients: list[_Connection] = []
        self._pending: deque[tuple[float, bytes]] = deque(maxlen=_QUEUE_SIZE)
        self._lock = threading.Lock()

    def attach(self, connection: _Connection, greeting: bytes) -> bool:
        """Registra a conexão, envia o cumprimento e depois os eventos da fila.

        Retorna `False` se o limite foi atingido ou se o envio falhou.
        """
        with self._lock:
            if len(self._clients) >= self._max_clients:
                return False
            self._clients.append(connection)
            now = self._clock()
            try:
                connection.send(greeting)
                while self._pending:
                    queued_at, frame = self._pending.popleft()
                    if now - queued_at <= _QUEUE_SECONDS:
                        connection.send(frame)
            except OSError:
                self._clients.remove(connection)
                return False
            return True

    def remove(self, connection: _Connection) -> None:
        """Remove a conexão, se ainda registrada."""
        with self._lock:
            if connection in self._clients:
                self._clients.remove(connection)

    def count(self) -> int:
        """Quantidade de avatares conectados."""
        with self._lock:
            return len(self._clients)

    def speak(self, text: str, emotion: str = "neutral") -> int:
        """Envia uma fala a todos os avatares e retorna quantos a receberam.

        Texto acima de 1000 caracteres é cortado.
        """
        if not isinstance(text, str) or not text.strip():
            raise ValueError("Texto da fala vazio")
        if emotion not in EMOTIONS:
            raise ValueError("Emoção inválida")
        return self.emit({"type": "speak", "text": text[:_MAX_SPEAK_CHARS], "emotion": emotion})

    def emit(self, event: dict[str, Any]) -> int:
        """Difunde um evento JSON a todas as janelas e retorna quantas o receberam.

        Sem janela conectada, guarda o evento na fila (até 20). Conexões que falham são descartadas.
        """
        frame = encode_frame(_OP_TEXT, json.dumps(event, ensure_ascii=False).encode("utf-8"))
        with self._lock:
            targets = list(self._clients)
            if not targets:
                if event.get("type") in {"speak", "card", "decided"}:
                    self._pending.append((self._clock(), frame))
                return 0
        delivered = 0
        for connection in targets:
            try:
                connection.send(frame)
                delivered += 1
            except OSError:
                self.remove(connection)
                connection.close_socket()
        return delivered


@dataclass
class _Session:
    """Estado de uma conexão autenticada: última fala aceita e decisões inválidas seguidas."""

    last_say: float | None = None
    invalid: int = 0


def create_avatar_server(
    host: str,
    port: int,
    hub: AvatarHub,
    token: str,
    *,
    on_say: Callable[[str], None] | None = None,
    on_decision: Callable[[int, bool, str], str | None] | None = None,
    on_cancel: Callable[[], None] | None = None,
    auth_timeout: float = 5.0,
    clock: Callable[[], float] = time.monotonic,
) -> ThreadingHTTPServer:
    """Cria o servidor; o chamador decide quando `serve_forever` e `shutdown` rodam.

    `on_decision(card, confirm, peer_ip)` devolve o texto de resultado, ou `None` para decisão
    inválida. Na terceira inválida seguida, `on_cancel()` roda e a conexão fecha com 1008.
    """
    if not isinstance(token, str) or len(token) < _MIN_TOKEN_CHARS:
        raise ValueError("Token do avatar muito curto")
    secret = token.encode("utf-8")

    class Handler(BaseHTTPRequestHandler):
        """Atende só `GET /ws/avatar` com upgrade para WebSocket."""

        timeout = 10

        def log_message(self, format: str, *args: Any) -> None:
            """Silencia o log padrão, que traria caminhos e endereços."""
            return None

        def do_GET(self) -> None:
            """Valida o upgrade, responde 101 e atende o avatar."""
            path = urlsplit(self.path).path
            if path in _PAGES:
                self._send_page(*_PAGES[path])
                return
            key = self.headers.get("Sec-WebSocket-Key", "")
            if path != _PATH:
                self.send_error(404)
                return
            if (
                self.headers.get("Upgrade", "").lower() != "websocket"
                or "upgrade" not in self.headers.get("Connection", "").lower()
                or self.headers.get("Sec-WebSocket-Version") != "13"
                or not _valid_key(key)
            ):
                self.send_error(400)
                return
            self.wfile.write(
                (
                    "HTTP/1.1 101 Switching Protocols\r\n"
                    "Upgrade: websocket\r\nConnection: Upgrade\r\n"
                    f"Sec-WebSocket-Accept: {accept_key(key)}\r\n\r\n"
                ).encode("ascii")
            )
            self.close_connection = True
            self._serve()

        def _send_page(self, name: str, csp: str) -> None:
            try:
                body = Path(__file__).with_name(name).read_bytes()
            except OSError:
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Content-Security-Policy", csp)
            self.end_headers()
            self.wfile.write(body)

        def _serve(self) -> None:
            connection = _Connection(self.connection)
            registered = False
            try:
                self.connection.settimeout(auth_timeout)
                opcode, payload = read_frame(self.rfile)
                if opcode != _OP_TEXT or not _authenticated(payload, secret):
                    _close(connection, 1008)
                    return
                if not hub.attach(connection, _READY_FRAME):
                    _close(connection, 1013)
                    return
                registered = True
                self.connection.settimeout(_SEND_SECONDS)
                self._listen(connection)
            except WebSocketError as error:
                _close(connection, error.code)
            except OSError:
                _LOGGER.debug("conexão do avatar encerrada")
            finally:
                if registered:
                    hub.remove(connection)

        def _listen(self, connection: _Connection) -> None:
            session = _Session()
            while True:
                # Timeout de leitura inutiliza SocketIO; confira o buffer sem bloquear.
                with connection._lock:
                    self.connection.setblocking(False)
                    try:
                        buffered = bool(self.rfile.peek(1))
                    finally:
                        self.connection.settimeout(_SEND_SECONDS)
                if (
                    not buffered
                    and not select.select([self.connection], [], [], _KEEPALIVE_SECONDS)[0]
                ):
                    connection.send(encode_frame(_OP_PING))
                    continue
                self.connection.settimeout(_FRAME_SECONDS)
                opcode, payload = read_frame(self.rfile)
                self.connection.settimeout(_SEND_SECONDS)
                if opcode == _OP_PING:
                    connection.send(encode_frame(_OP_PONG, payload))
                elif opcode == _OP_CLOSE:
                    connection.send(encode_frame(_OP_CLOSE, payload[:2]))
                    return
                elif opcode == _OP_TEXT and not self._client_message(connection, session, payload):
                    _close(connection, 1008)
                    return

        def _client_message(
            self, connection: _Connection, session: _Session, payload: bytes
        ) -> bool:
            """Trata um frame de texto do cliente; `False` pede o fechamento com 1008."""
            try:
                message = json.loads(payload.decode("utf-8"))
            except (UnicodeError, json.JSONDecodeError):
                return True
            if not isinstance(message, dict):
                return True
            if message.get("type") == "say":
                self._say(connection, session, message.get("text"))
            elif message.get("type") == "decision":
                return self._decision(connection, session, message)
            return True

        def _say(self, connection: _Connection, session: _Session, text: Any) -> None:
            if not isinstance(text, str) or not text.strip():
                _reply_error(connection, "Mensagem vazia.")
                return
            if len(text) > _MAX_SAY_CHARS:
                _reply_error(connection, "Mensagem longa demais.")
                return
            now = clock()
            if session.last_say is not None and now - session.last_say < _SAY_INTERVAL_SECONDS:
                _reply_error(connection, "Aguarde um segundo.")
                return
            session.last_say = now
            if on_say is not None:
                on_say(text)

        def _decision(self, connection: _Connection, session: _Session, message: dict) -> bool:
            card, confirm = message.get("card"), message.get("confirm")
            valid = (
                isinstance(card, int) and not isinstance(card, bool) and isinstance(confirm, bool)
            )
            result = None
            if valid and on_decision is not None:
                result = on_decision(card, confirm, self.client_address[0])
            if result is not None:
                session.invalid = 0
                return True
            session.invalid += 1
            if session.invalid >= 3:
                if on_cancel is not None:
                    on_cancel()
                return False
            _reply_error(connection, "Decisão recusada.")
            return True

    return ThreadingHTTPServer((host, port), Handler)


def _reply_error(connection: _Connection, text: str) -> None:
    """Responde ao cliente com um erro curto e fixo."""
    message = json.dumps({"type": "error", "text": text}, ensure_ascii=False)
    connection.send(encode_frame(_OP_TEXT, message.encode("utf-8")))


def _valid_key(key: str) -> bool:
    try:
        return len(base64.b64decode(key, validate=True)) == 16
    except (binascii.Error, ValueError):
        return False


def _authenticated(payload: bytes, secret: bytes) -> bool:
    try:
        message = json.loads(payload.decode("utf-8"))
    except (UnicodeError, json.JSONDecodeError):
        return False
    if not isinstance(message, dict) or message.get("type") != "auth":
        return False
    candidate = message.get("token")
    return isinstance(candidate, str) and hmac.compare_digest(candidate.encode("utf-8"), secret)


def _close(connection: _Connection, code: int) -> None:
    with contextlib.suppress(OSError):
        connection.send(encode_frame(_OP_CLOSE, struct.pack(">H", code)))
