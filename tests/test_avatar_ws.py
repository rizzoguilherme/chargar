"""Testes do servidor WebSocket do avatar, com sockets reais só em loopback."""

import base64
import json
import os
import socket
import struct
import threading
import time
import unittest
from unittest.mock import patch

_SHARED_KEY = "chave-sintetica-de-teste-0123456789"


def _masked(opcode: int, payload: bytes, *, fin: bool = True, mask: bool = True) -> bytes:
    """Monta um frame de cliente, com opções para violar o protocolo."""
    length = len(payload)
    head = bytes([(0x80 if fin else 0) | opcode])
    flag = 0x80 if mask else 0
    if length < 126:
        head += bytes([flag | length])
    else:
        head += bytes([flag | 126]) + struct.pack(">H", length)
    if not mask:
        return head + payload
    key = os.urandom(4)
    return head + key + bytes(byte ^ key[index % 4] for index, byte in enumerate(payload))


def _read(sock: socket.socket, size: int) -> bytes:
    data = b""
    while len(data) < size:
        chunk = sock.recv(size - len(data))
        if not chunk:
            raise ConnectionError("fechado")
        data += chunk
    return data


def _read_server_frame(sock: socket.socket) -> tuple[int, bytes]:
    first, second = _read(sock, 2)
    length = second & 0x7F
    if length == 126:
        length = struct.unpack(">H", _read(sock, 2))[0]
    return first & 0x0F, _read(sock, length)


class AvatarServerTests(unittest.TestCase):
    """Exercita handshake, autenticação, difusão e limites."""

    def setUp(self) -> None:
        """Sobe o servidor numa porta livre de loopback, com callbacks que só gravam."""
        from central_ia.avatar_ws import AvatarHub, create_avatar_server

        self.hub = AvatarHub(max_clients=2)
        self.said: list[str] = []
        self.decisions: list[tuple[int, bool, str]] = []
        self.cancelled: list[bool] = []
        self.decision_result: str | None = "Resultado"

        def on_decision(card: int, confirm: bool, peer: str) -> str | None:
            self.decisions.append((card, confirm, peer))
            return self.decision_result

        self.server = create_avatar_server(
            "127.0.0.1",
            0,
            self.hub,
            _SHARED_KEY,
            on_say=self.said.append,
            on_decision=on_decision,
            on_cancel=lambda: self.cancelled.append(True),
            auth_timeout=0.5,
        )
        self.port = self.server.server_address[1]
        thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(self._stop)
        self.sockets: list[socket.socket] = []

    def _stop(self) -> None:
        for sock in self.sockets:
            sock.close()
        self.server.shutdown()
        self.server.server_close()

    def _handshake(self, path: str = "/ws/avatar", **overrides: str) -> tuple[socket.socket, bytes]:
        sock = socket.create_connection(("127.0.0.1", self.port), timeout=3)
        self.sockets.append(sock)
        key = base64.b64encode(os.urandom(16)).decode()
        headers = {
            "Host": "localhost",
            "Upgrade": "websocket",
            "Connection": "Upgrade",
            "Sec-WebSocket-Key": key,
            "Sec-WebSocket-Version": "13",
        }
        headers.update(overrides)
        request = f"GET {path} HTTP/1.1\r\n" + "".join(f"{k}: {v}\r\n" for k, v in headers.items())
        sock.sendall((request + "\r\n").encode())
        response = b""
        while b"\r\n\r\n" not in response:
            chunk = sock.recv(1024)
            if not chunk:
                break
            response += chunk
        return sock, response

    def _connect(self) -> socket.socket:
        sock, response = self._handshake()
        self.assertTrue(response.startswith(b"HTTP/1.1 101"))
        auth = json.dumps({"type": "auth", "token": _SHARED_KEY}).encode()
        sock.sendall(_masked(0x1, auth))
        opcode, payload = _read_server_frame(sock)
        self.assertEqual((opcode, json.loads(payload)), (0x1, {"type": "ready"}))
        return sock

    def test_accept_key_matches_rfc_example(self):
        from central_ia.avatar_ws import accept_key

        self.assertEqual(accept_key("dGhlIHNhbXBsZSBub25jZQ=="), "s3pPLMBiTxaQ9kYGzzhZRbK+xOo=")

    def test_authenticated_client_receives_speak(self):
        sock = self._connect()

        self.assertEqual(self.hub.speak("Lote pronto", "happy"), 1)

        opcode, payload = _read_server_frame(sock)
        self.assertEqual(opcode, 0x1)
        self.assertEqual(
            json.loads(payload), {"type": "speak", "text": "Lote pronto", "emotion": "happy"}
        )

    def test_idle_client_keeps_card_and_accepts_coalesced_frames_after_pong(self):
        """Keepalive não encerra o canal nem perde frames já lidos pelo buffer."""
        with patch("central_ia.avatar_ws._KEEPALIVE_SECONDS", 0.03):
            sock = self._connect()
            card = {"type": "card", "card": 7, "text": "Escrita sintética"}
            self.assertEqual(self.hub.emit(card), 1)
            self.assertEqual(json.loads(_read_server_frame(sock)[1]), card)
            for _ in range(2):
                opcode, payload = _read_server_frame(sock)
                self.assertEqual(opcode, 0x9)
                sock.sendall(_masked(0xA, payload))
            say = json.dumps({"type": "say", "text": "ainda conectado"}).encode()
            sock.sendall(_masked(0x1, say) + _masked(0x9, b"sync"))
            self.assertEqual(_read_server_frame(sock), (0xA, b"sync"))
            self.assertEqual(self.said, ["ainda conectado"])
            self.assertEqual(self.hub.count(), 1)
            self.assertEqual(self.cancelled, [])

    def test_emit_waits_until_idle_peek_restores_blocking_socket(self):
        """Backpressure não derruba emissão concorrente com a consulta não bloqueante."""
        peek_started = threading.Event()
        release_peek = threading.Event()
        emitted = threading.Event()
        delivered = []
        setblocking = socket.socket.setblocking
        sendall = socket.socket.sendall

        def pause_nonblocking(sock, flag):
            setblocking(sock, flag)
            if not flag:
                peek_started.set()
                release_peek.wait(3)

        def backpressure(sock, data, *args):
            if sock.gettimeout() == 0:
                raise BlockingIOError("backpressure sintética")
            return sendall(sock, data, *args)

        def emit():
            delivered.append(self.hub.emit({"type": "card", "card": 7, "text": "Teste"}))
            emitted.set()

        with (
            patch.object(socket.socket, "setblocking", pause_nonblocking),
            patch.object(socket.socket, "sendall", backpressure),
        ):
            sock = self._connect()
            self.assertTrue(peek_started.wait(1))
            worker = threading.Thread(target=emit)
            worker.start()
            try:
                self.assertFalse(emitted.wait(0.05))
            finally:
                release_peek.set()
                worker.join(2)
            self.assertEqual(delivered, [1])
            self.assertEqual(json.loads(_read_server_frame(sock)[1])["type"], "card")
            self.assertEqual(self.hub.count(), 1)

    def test_wrong_token_is_closed_and_never_receives_speech(self):
        sock, _ = self._handshake()
        bad = json.dumps({"type": "auth", "token": "x" * 20}).encode()
        sock.sendall(_masked(0x1, bad))

        opcode, payload = _read_server_frame(sock)

        self.assertEqual(opcode, 0x8)
        self.assertEqual(struct.unpack(">H", payload)[0], 1008)
        self.assertEqual(self.hub.speak("segredo"), 0)

    def test_silent_client_is_dropped_after_auth_timeout(self):
        sock, _ = self._handshake()

        with self.assertRaises(ConnectionError):
            _read_server_frame(sock)
        self.assertEqual(self.hub.count(), 0)

    def test_rejects_unmasked_fragmented_and_oversized_frames(self):
        cases = (
            (_masked(0x1, b"{}", mask=False), 1002),
            (_masked(0x1, b"{}", fin=False), 1003),
            (_masked(0x1, b"a" * 8257), 1009),
        )
        for frame, code in cases:
            with self.subTest(code=code):
                sock, _ = self._handshake()
                sock.sendall(frame)
                opcode, payload = _read_server_frame(sock)
                self.assertEqual(opcode, 0x8)
                self.assertEqual(struct.unpack(">H", payload)[0], code)

    def test_bad_handshakes_are_refused(self):
        _, wrong_path = self._handshake(path="/outro")
        _, no_upgrade = self._handshake(Upgrade="nada")
        _, bad_key = self._handshake(**{"Sec-WebSocket-Key": "curta"})
        _, bad_version = self._handshake(**{"Sec-WebSocket-Version": "8"})

        self.assertTrue(wrong_path.startswith(b"HTTP/1.0 404") or b" 404 " in wrong_path[:20])
        for response in (no_upgrade, bad_key, bad_version):
            self.assertIn(b" 400 ", response[:20])

    def test_serves_client_page_with_security_headers(self):
        for path in ("/", "/avatar"):
            with self.subTest(path=path):
                sock = socket.create_connection(("127.0.0.1", self.port), timeout=3)
                self.sockets.append(sock)
                sock.sendall(f"GET {path} HTTP/1.1\r\nHost: localhost\r\n\r\n".encode())
                data = b""
                while chunk := sock.recv(65536):
                    data += chunk
                head, _, body = data.partition(b"\r\n\r\n")
                self.assertIn(b" 200 ", head.split(b"\r\n")[0])
                lowered = head.lower()
                self.assertIn(b"content-security-policy: default-src 'none'", lowered)
                self.assertIn(b"x-content-type-options: nosniff", lowered)
                self.assertIn(b"no-store", lowered)
                self.assertIn(b"/ws/avatar", body)
                self.assertNotIn(_SHARED_KEY.encode(), body)

    def test_ping_gets_pong_and_close_is_echoed(self):
        sock = self._connect()

        sock.sendall(_masked(0x9, b"oi"))
        self.assertEqual(_read_server_frame(sock), (0xA, b"oi"))
        sock.sendall(_masked(0x8, struct.pack(">H", 1000)))
        opcode, _ = _read_server_frame(sock)

        self.assertEqual(opcode, 0x8)

    def test_connection_limit_and_cleanup(self):
        first, second = self._connect(), self._connect()
        third, _ = self._handshake()
        auth = json.dumps({"type": "auth", "token": _SHARED_KEY}).encode()
        third.sendall(_masked(0x1, auth))

        opcode, payload = _read_server_frame(third)

        self.assertEqual((opcode, struct.unpack(">H", payload)[0]), (0x8, 1013))
        first.close()
        deadline = time.time() + 3
        while self.hub.count() > 1 and time.time() < deadline:
            self.hub.speak("limpeza")
            time.sleep(0.05)
        self.assertEqual(self.hub.count(), 1)
        second.close()

    def test_speak_validates_and_truncates(self):
        sock = self._connect()

        for text, emotion in (("", "neutral"), ("   ", "neutral"), ("oi", "furioso")):
            with self.subTest(text=text, emotion=emotion), self.assertRaises(ValueError):
                self.hub.speak(text, emotion)
        self.hub.speak("a" * 5000)

        _, payload = _read_server_frame(sock)
        self.assertEqual(len(json.loads(payload)["text"]), 1000)

    def test_short_token_is_rejected(self):
        from central_ia.avatar_ws import AvatarHub, create_avatar_server

        with self.assertRaises(ValueError):
            create_avatar_server("127.0.0.1", 0, AvatarHub(), "curto")

    def _send_json(self, sock: socket.socket, message: dict) -> None:
        sock.sendall(_masked(0x1, json.dumps(message).encode()))

    def _sync(self, sock: socket.socket) -> list[dict]:
        """Ping/pong garante que o servidor já processou os frames enviados antes."""
        sock.sendall(_masked(0x9, b"sync"))
        received = []
        while True:
            opcode, payload = _read_server_frame(sock)
            if opcode == 0xA:
                self.assertEqual(payload, b"sync")
                return received
            received.append(json.loads(payload))

    def test_say_is_delivered_to_callback(self):
        sock = self._connect()

        self._send_json(sock, {"type": "say", "text": "oi"})

        self.assertEqual(self._sync(sock), [])
        self.assertEqual(self.said, ["oi"])

    def test_say_accepts_2000_four_byte_characters(self):
        sock = self._connect()
        text = "\U0001f600" * 2000
        payload = json.dumps({"type": "say", "text": text}, ensure_ascii=False).encode()
        sock.sendall(_masked(0x1, payload))

        self.assertEqual(self._sync(sock), [])
        self.assertEqual(self.said, [text])

    def test_say_empty_or_over_2000_chars_gets_error_event(self):
        sock = self._connect()

        self._send_json(sock, {"type": "say", "text": "   "})
        self._send_json(sock, {"type": "say", "text": "a" * 2001})

        errors = self._sync(sock)
        self.assertEqual([item["type"] for item in errors], ["error", "error"])
        self.assertEqual(self.said, [])

    def test_say_rate_limited_to_1_per_second(self):
        sock = self._connect()

        self._send_json(sock, {"type": "say", "text": "um"})
        self._send_json(sock, {"type": "say", "text": "dois"})

        errors = self._sync(sock)
        self.assertEqual([item["type"] for item in errors], ["error"])
        self.assertEqual(self.said, ["um"])

    def test_frame_of_8256_bytes_is_accepted(self):
        sock = self._connect()
        base = len(json.dumps({"type": "zzz", "pad": ""}).encode())
        message = {"type": "zzz", "pad": "a" * (8256 - base)}
        sock.sendall(_masked(0x1, json.dumps(message).encode()))

        self.assertEqual(self._sync(sock), [])

    def test_decision_passes_peer_ip(self):
        sock = self._connect()

        self._send_json(sock, {"type": "decision", "card": 7, "confirm": True})

        self.assertEqual(self._sync(sock), [])
        self.assertEqual(self.decisions, [(7, True, "127.0.0.1")])

    def test_three_invalid_decisions_close_1008(self):
        self.decision_result = None
        sock = self._connect()
        for _ in range(3):
            self._send_json(sock, {"type": "decision", "card": 7, "confirm": False})

        self.assertEqual(_read_server_frame(sock)[0], 0x1)
        self.assertEqual(_read_server_frame(sock)[0], 0x1)
        opcode, payload = _read_server_frame(sock)
        self.assertEqual((opcode, struct.unpack(">H", payload)[0]), (0x8, 1008))
        self.assertEqual(self.cancelled, [True])

    def test_valid_decision_resets_invalid_count(self):
        sock = self._connect()
        steps = [(None, 2), ("Aprovado", 1), (None, 2)]
        for result, count in steps:
            self.decision_result = result
            for _ in range(count):
                self._send_json(sock, {"type": "decision", "card": 1, "confirm": True})
            self._sync(sock)

        self.assertEqual(self.cancelled, [])
        self.assertEqual(len(self.decisions), 5)

    def test_unknown_type_is_ignored(self):
        sock = self._connect()

        self._send_json(sock, {"type": "zzz"})

        self.assertEqual(self._sync(sock), [])
        self.assertEqual(self.said, [])

    def test_emit_fans_out_to_all_clients(self):
        first, second = self._connect(), self._connect()

        self.assertEqual(self.hub.emit({"type": "state", "value": "idle"}), 2)

        for sock in (first, second):
            _, payload = _read_server_frame(sock)
            self.assertEqual(json.loads(payload), {"type": "state", "value": "idle"})

    def test_emit_without_clients_is_queued_and_flushed_on_auth(self):
        self.assertEqual(self.hub.emit({"type": "speak", "text": "guardado"}), 0)

        sock = self._connect()

        _, payload = _read_server_frame(sock)
        self.assertEqual(json.loads(payload), {"type": "speak", "text": "guardado"})


class _FakeSocket:
    """Socket de mentira que guarda os bytes enviados."""

    def __init__(self) -> None:
        self.sent: list[bytes] = []

    def sendall(self, data: bytes) -> None:
        self.sent.append(data)

    def close(self) -> None:
        return None


def _decoded(sock: _FakeSocket) -> list[dict]:
    """Decodifica os frames de texto do servidor gravados no socket de mentira."""
    raw = b"".join(sock.sent)
    messages = []
    index = 0
    while index < len(raw):
        length = raw[index + 1] & 0x7F
        index += 2
        if length == 126:
            length = struct.unpack(">H", raw[index : index + 2])[0]
            index += 2
        messages.append(json.loads(raw[index : index + length]))
        index += length
    return messages


class AvatarHubFilaTests(unittest.TestCase):
    """Fila de eventos para janela ausente, com relógio injetado."""

    def setUp(self) -> None:
        """Cria o hub com relógio controlado pelo teste."""
        from central_ia.avatar_ws import AvatarHub

        self.now = [0.0]
        self.hub = AvatarHub(clock=lambda: self.now[0])

    def _attach(self) -> _FakeSocket:
        from central_ia.avatar_ws import _Connection, encode_frame

        sock = _FakeSocket()
        ready = encode_frame(0x1, b'{"type":"ready"}')
        self.assertTrue(self.hub.attach(_Connection(sock), ready))
        return sock

    def test_queue_keeps_only_last_20_events(self):
        for index in range(25):
            self.hub.emit({"type": "speak", "text": str(index)})

        sock = self._attach()

        self.assertEqual(
            [item.get("text") for item in _decoded(sock)[1:]],
            [str(index) for index in range(5, 25)],
        )

    def test_queue_drops_events_older_than_600_seconds(self):
        self.hub.emit({"type": "speak", "text": "antigo"})
        self.now[0] = 601.0

        sock = self._attach()

        self.assertEqual(_decoded(sock), [{"type": "ready"}])

    def test_queue_keeps_events_up_to_600_seconds(self):
        self.hub.emit({"type": "speak", "text": "recente"})
        self.now[0] = 600.0

        sock = self._attach()

        self.assertEqual(_decoded(sock)[1:], [{"type": "speak", "text": "recente"}])

    def test_transient_states_do_not_evict_queued_answers(self):
        self.hub.emit({"type": "speak", "text": "resposta"})
        for _ in range(20):
            self.hub.emit({"type": "state", "value": "idle"})

        sock = self._attach()

        self.assertEqual(_decoded(sock)[1:], [{"type": "speak", "text": "resposta"}])


if __name__ == "__main__":
    unittest.main()


class JanelaPaginaTests(unittest.TestCase):
    """Página nova da janela em `/`, com CSP sem CDN; `/avatar` segue com a página antiga."""

    def setUp(self) -> None:
        """Sobe o servidor HTTP da página em loopback."""
        from central_ia.avatar_ws import AvatarHub, create_avatar_server

        self.server = create_avatar_server("127.0.0.1", 0, AvatarHub(), _SHARED_KEY)
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def _get(self, path: str) -> tuple[bytes, bytes]:
        with socket.create_connection(("127.0.0.1", self.port), timeout=3) as sock:
            sock.sendall(f"GET {path} HTTP/1.1\r\nHost: localhost\r\n\r\n".encode())
            data = b""
            while chunk := sock.recv(65536):
                data += chunk
        head, _, body = data.partition(b"\r\n\r\n")
        return head.lower(), body

    def test_root_serves_janela_page_with_strict_csp_and_no_cdn(self):
        head, body = self._get("/")

        self.assertIn(
            b"content-security-policy: default-src 'none'; script-src 'unsafe-inline'; "
            b"style-src 'unsafe-inline'; connect-src ws: wss:; img-src data:; "
            b"base-uri 'none'; frame-ancestors 'none'",
            head,
        )
        self.assertNotIn(b"cdn.", body)
        for element_id in (
            b"personagem",
            b"estado",
            b"cartao",
            b"confirmar",
            b"recusar",
            b"historico",
            b"texto",
            b"enviar",
        ):
            self.assertIn(b'id="' + element_id + b'"', body)
        self.assertIn(b"data:image/webp;base64,", body)
        self.assertNotIn(_SHARED_KEY.encode(), body)

    def test_avatar_path_keeps_the_old_page(self):
        head, body = self._get("/avatar")

        self.assertIn(b"cdn.jsdelivr.net", head)
        self.assertNotIn(b'id="cartao"', body)
