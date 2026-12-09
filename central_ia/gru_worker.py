"""Trabalhador da GRU: HTTP mínimo com Bearer que gera os PDFs e devolve os bytes.

Roda na VM pequena. Não fala com Telegram nem com modelo: recebe o lote já preparado, gera um
PDF por item e responde. Quem pede a conferência humana (CONFIRMO/REPROVAR) é o chamador.
"""

from __future__ import annotations

import base64
import hmac
import json
import logging
import os
import threading
from collections.abc import Callable, Mapping
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory

from central_ia.gru_browser import generate_prepared_pdfs

_LOGGER = logging.getLogger(__name__)
_MAX_BODY = 64 * 1024
_MIN_TOKEN = 16
Generator = Callable[[list[dict[str, str]], Path], list[Path]]


def read_worker_token(path: str) -> bytes:
    """Lê o token do arquivo; a mensagem de erro nunca traz o conteúdo."""
    try:
        token = Path(path).read_text(encoding="utf-8").strip().encode("utf-8")
    except OSError as error:
        raise ValueError("GRU_WORKER_TOKEN_FILE ilegível") from error
    if len(token) < _MIN_TOKEN:
        raise ValueError("token do trabalhador curto demais")
    return token


def _valid_batch(value: object) -> list[dict[str, str]] | None:
    if not isinstance(value, list) or not 1 <= len(value) <= 10:
        return None
    for item in value:
        if not isinstance(item, dict) or not all(
            isinstance(k, str) and isinstance(v, str) for k, v in item.items()
        ):
            return None
    return value


def create_worker(
    host: str, port: int, token: bytes, generate: Generator = generate_prepared_pdfs
) -> ThreadingHTTPServer:
    """Cria o servidor; uma geração por vez (a VM tem pouca memória)."""
    lock = threading.Lock()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: object) -> None:  # noqa: A002
            """Sem log de acesso: o caminho e o corpo não devem ir para o journal."""

        def _reply(self, status: int, payload: Mapping[str, object]) -> None:
            body = json.dumps(payload).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self) -> None:  # noqa: N802
            if self.path != "/gru":
                self._reply(404, {"error": "não encontrado"})
                return
            sent = self.headers.get("Authorization", "").removeprefix("Bearer ").encode("utf-8")
            if not hmac.compare_digest(sent, token):
                self._reply(401, {"error": "negado"})
                return
            try:
                length = int(self.headers.get("Content-Length", ""))
            except ValueError:
                length = -1
            if not 0 < length <= _MAX_BODY:
                self._reply(400, {"error": "corpo inválido"})
                return
            try:
                prepared = _valid_batch(json.loads(self.rfile.read(length)).get("prepared"))
            except (ValueError, AttributeError):
                prepared = None
            if prepared is None:
                self._reply(400, {"error": "lote inválido"})
                return
            with lock, TemporaryDirectory(prefix="gru-worker-") as directory:
                try:
                    paths = generate(prepared, Path(directory))
                    pdfs = [base64.b64encode(p.read_bytes()).decode("ascii") for p in paths]
                except (OSError, RuntimeError, TimeoutError, ValueError) as error:
                    _LOGGER.warning("falha ao gerar a GRU: %s", type(error).__name__)
                    self._reply(502, {"error": "falha ao gerar a GRU"})
                    return
            self._reply(200, {"pdfs": pdfs})

    return ThreadingHTTPServer((host, port), Handler)


def run() -> None:
    """Sobe o trabalhador com GRU_WORKER_HOST, GRU_WORKER_PORT e GRU_WORKER_TOKEN_FILE."""
    token = read_worker_token(os.environ.get("GRU_WORKER_TOKEN_FILE", ""))
    server = create_worker(
        os.environ.get("GRU_WORKER_HOST", "127.0.0.1"),
        int(os.environ.get("GRU_WORKER_PORT", "8710")),
        token,
    )
    _LOGGER.info("Trabalhador da GRU ouvindo em %s:%s", *server.server_address[:2])
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        _LOGGER.info("Trabalhador da GRU encerrado")


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    run()
