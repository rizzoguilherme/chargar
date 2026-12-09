"""Testes do trabalhador da GRU e do cliente remoto, com servidor real em 127.0.0.1."""

import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from central_ia.gru_remote import RemoteGruGenerator
from central_ia.gru_worker import create_worker, read_worker_token

_KEY = "token-sintetico-0123456789abcdef"
_ITEM = {"ug": "1", "service": "2"}


def _fake_generate(prepared, output_dir):
    paths = []
    for number, _ in enumerate(prepared, start=1):
        path = output_dir / f"gru-{number}.pdf"
        path.write_bytes(b"%PDF-1.4 sintetico")
        paths.append(path)
    return paths


def _failing_generate(prepared, output_dir):
    raise RuntimeError("navegador caiu")


class _ServerCase(unittest.TestCase):
    def _serve(self, generate=_fake_generate):
        server = create_worker("127.0.0.1", 0, _KEY.encode(), generate)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 2)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return f"http://127.0.0.1:{server.server_address[1]}"

    def _post(self, url, body, key=_KEY, path="/gru"):
        payload = body if isinstance(body, bytes) else json.dumps(body).encode()
        headers = {"Authorization": f"Bearer {key}"}
        if len(payload) > 64 * 1024:
            # A recusa é pelo cabeçalho; enviar o corpo disputa com o fechamento TCP.
            headers["Content-Length"] = str(len(payload))
            payload = b""
        request = urllib.request.Request(  # noqa: S310 -- URL de 127.0.0.1 montada no teste
            url + path,
            data=payload,
            headers=headers,
        )
        try:
            with urllib.request.urlopen(request, timeout=5) as response:  # noqa: S310
                return response.status, json.loads(response.read())
        except urllib.error.HTTPError as error:
            return error.code, json.loads(error.read())


class WorkerTests(_ServerCase):
    def test_generates_pdfs(self):
        status, body = self._post(self._serve(), {"prepared": [_ITEM, _ITEM]})

        self.assertEqual(status, 200)
        self.assertEqual(len(body["pdfs"]), 2)

    def test_rejects_wrong_or_missing_token(self):
        url = self._serve()

        self.assertEqual(self._post(url, {"prepared": [_ITEM]}, key="errado")[0], 401)
        self.assertEqual(self._post(url, {"prepared": [_ITEM]}, key="")[0], 401)

    def test_rejects_invalid_batches(self):
        url = self._serve()
        for body in (
            {"prepared": []},
            {"prepared": [_ITEM] * 11},
            {"prepared": ["x"]},
            {"prepared": [{"ug": 1}]},
            {"outro": 1},
            b"nao e json",
            b"x" * (64 * 1024 + 1),
        ):
            self.assertEqual(self._post(url, body)[0], 400, body if len(str(body)) < 80 else "")

    def test_unknown_path_is_404(self):
        self.assertEqual(self._post(self._serve(), {}, path="/outro")[0], 404)

    def test_oversized_batch_check_survives_early_http_rejection(self) -> None:
        """Reproduz o fechamento antes do upload sem depender da ordem da suíte."""
        closed = threading.Event()
        shutdown_request = ThreadingHTTPServer.shutdown_request
        send = HTTPConnection.send

        def _shutdown_request(server, request):
            shutdown_request(server, request)
            closed.set()

        def _send(connection, data):
            if isinstance(data, bytes) and len(data) > 64 * 1024:
                self.assertTrue(closed.wait(2), "o cabeçalho deveria bastar para recusar")
            return send(connection, data)

        with (
            patch.object(ThreadingHTTPServer, "shutdown_request", _shutdown_request),
            patch.object(HTTPConnection, "send", _send),
        ):
            status, body = self._post(self._serve(), b"x" * (64 * 1024 + 1))

        self.assertEqual(status, 400)
        self.assertEqual(body, {"error": "corpo inválido"})

    def test_generation_failure_is_502_without_details(self):
        status, body = self._post(self._serve(_failing_generate), {"prepared": [_ITEM]})

        self.assertEqual(status, 502)
        self.assertNotIn("navegador", json.dumps(body))

    def test_token_file_validation(self):
        with tempfile.TemporaryDirectory() as directory:
            good = Path(directory) / "t.key"
            good.write_text(_KEY + "\n", encoding="utf-8")
            short = Path(directory) / "s.key"
            short.write_text("curto", encoding="utf-8")

            self.assertEqual(read_worker_token(str(good)), _KEY.encode())
            with self.assertRaises(ValueError):
                read_worker_token(str(short))
            with self.assertRaises(ValueError):
                read_worker_token(str(Path(directory) / "nao-existe"))


class RemoteGeneratorTests(_ServerCase):
    def test_writes_pdfs_locally(self):
        url = self._serve()
        with tempfile.TemporaryDirectory() as directory:
            paths = RemoteGruGenerator(url, _KEY, Path(directory))([_ITEM, _ITEM])

            self.assertEqual([p.name for p in paths], ["gru-1.pdf", "gru-2.pdf"])
            self.assertTrue(paths[0].read_bytes().startswith(b"%PDF"))

    def test_failures_become_runtime_error(self):
        with tempfile.TemporaryDirectory() as directory:
            out = Path(directory)
            with self.assertRaises(RuntimeError):
                RemoteGruGenerator(self._serve(_failing_generate), _KEY, out)([_ITEM])
            with self.assertRaises(RuntimeError):
                RemoteGruGenerator(self._serve(), "token-errado-123456789", out)([_ITEM])
            with self.assertRaises(RuntimeError):
                RemoteGruGenerator("http://127.0.0.1:9", _KEY, out, timeout=1)([_ITEM])

    def test_rejects_bad_url(self):
        with self.assertRaises(ValueError):
            RemoteGruGenerator("file:///etc/passwd", _KEY, Path("."))

    def test_runtime_chooses_remote_only_with_url(self):
        from central_ia.telegram_runtime import _build_generator

        with tempfile.TemporaryDirectory() as directory:
            key = Path(directory) / "t.key"
            key.write_text(_KEY, encoding="utf-8")
            remote = _build_generator(
                {"GRU_WORKER_URL": "http://127.0.0.1:1", "GRU_WORKER_TOKEN_FILE": str(key)},
                Path(directory),
            )

            self.assertIsInstance(remote, RemoteGruGenerator)
            self.assertNotIsInstance(_build_generator({}, Path(directory)), RemoteGruGenerator)


if __name__ == "__main__":
    unittest.main()
