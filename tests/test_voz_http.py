"""Testes do servidor HTTP de voz ("Ok, Google" no tablet -> Chargar na Tailscale)."""

from __future__ import annotations

import http.client
import json
import tempfile
import threading
import unittest
from pathlib import Path

from central_ia.voz_http import create_voice_server, start_voice_server_from_env

_TOKEN = "v" * 40


def _post(
    port: int,
    path: str = "/voz",
    body: bytes | dict[str, object] = b"{}",
    token: str | None = _TOKEN,
) -> tuple[int, dict[str, object] | None]:
    raw = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode("utf-8")
    headers = {"Content-Type": "application/json", "Content-Length": str(len(raw))}
    if token is not None:
        headers["Authorization"] = f"Bearer {token}"
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        conn.request("POST", path, body=raw, headers=headers)
        resp = conn.getresponse()
        data = resp.read()
        parsed = json.loads(data.decode("utf-8")) if data else None
        return resp.status, parsed
    finally:
        conn.close()


class VozHttpTests(unittest.TestCase):
    def test_valid_voice_command_returns_reply_and_calls_handler(self) -> None:
        seen: list[str] = []
        server = create_voice_server(
            "127.0.0.1",
            0,
            _TOKEN,
            lambda text: seen.append(text) or f"Entendido: {text}",
        )
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            status, payload = _post(port, body={"text": "Qual a temperatura da sala?"})
            self.assertEqual(status, 200)
            self.assertEqual(
                payload,
                {"ok": True, "reply": "Entendido: Qual a temperatura da sala?"},
            )
            self.assertEqual(seen, ["Qual a temperatura da sala?"])
        finally:
            server.shutdown()
            server.server_close()

    def test_rejects_unauthorized_wrong_path_and_invalid_payloads(self) -> None:
        seen: list[str] = []
        server = create_voice_server("127.0.0.1", 0, _TOKEN, lambda text: seen.append(text) or "ok")
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            self.assertEqual(_post(port, token=None)[0], 401)
            self.assertEqual(_post(port, token="errado" * 8)[0], 401)
            self.assertEqual(_post(port, path="/outro", body={"text": "oi"})[0], 404)
            self.assertEqual(_post(port, body=b"nao-json")[0], 400)
            self.assertEqual(_post(port, body={"text": "   "})[0], 400)
            self.assertEqual(_post(port, body={"text": "a" * 1001})[0], 400)
            self.assertEqual(_post(port, body=b"x" * 9000)[0], 413)
            self.assertEqual(seen, [])
        finally:
            server.shutdown()
            server.server_close()

    def test_voice_never_confirms_writes_or_gru(self) -> None:
        seen: list[str] = []
        server = create_voice_server("127.0.0.1", 0, _TOKEN, lambda text: seen.append(text) or "ok")
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            for forbidden in (
                "CONFIRMO",
                "REPROVAR",
                "CONFIRMO ESCRITA",
                "CANCELAR ESCRITA",
                "/desligar",
                "Empresa: X\nCNPJ: 00.000.000/0001-00",
            ):
                status, payload = _post(port, body={"text": forbidden})
                self.assertEqual(status, 200)
                self.assertIsNotNone(payload)
                assert payload is not None
                self.assertFalse(payload["ok"])
                self.assertIn("Telegram", str(payload["reply"]))
            self.assertEqual(seen, [])
        finally:
            server.shutdown()
            server.server_close()

    def test_start_voice_server_from_env_reads_token_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            token_path = Path(tmp) / "voz.token"
            token_path.write_text(_TOKEN + "\n", encoding="utf-8")
            env = {
                "CHARGAR_VOICE_TOKEN_FILE": str(token_path),
                "CHARGAR_VOICE_HOST": "127.0.0.1",
                "CHARGAR_VOICE_PORT": "0",
            }
            server = start_voice_server_from_env(env, lambda t: f"Eco: {t}")
            self.assertIsNotNone(server)
            assert server is not None
            try:
                port = server.server_address[1]
                status, payload = _post(port, body={"text": "ligar luz"})
                self.assertEqual(status, 200)
                self.assertEqual(payload, {"ok": True, "reply": "Eco: ligar luz"})
            finally:
                server.shutdown()
                server.server_close()


if __name__ == "__main__":
    unittest.main()
