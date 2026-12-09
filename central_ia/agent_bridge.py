"""Servidor HTTP autenticado que encaminha tarefas aos executores da ponte."""

from __future__ import annotations

import base64
import hmac
import json
import logging
import math
import os
import shutil
import stat
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from central_ia.bridge_types import (
    AGENTS,
    MAX_FILE_BYTES,
    MAX_FILES,
    MAX_PROMPT_CHARS,
    MAX_TIMEOUT_S,
    TASK_KINDS,
    Runner,
    TaskRequest,
)
from central_ia.claude_usage_store import USAGE_FILE, daily_limit, summarize
from central_ia.image_paths import IMAGE_MIME_TYPES, IMAGE_ROOT
from central_ia.wire_sessions import WireSessions, load_sessions
from central_ia.maestri_wire import WireError

LOGGER = logging.getLogger(__name__)
MAX_BODY_BYTES = 64 * 1024


def make_handler(
    run: Runner,
    token: str,
    out_root: Path,
    *,
    max_pending: int = 3,
    queue_wait_s: float = 120.0,
    sessions: WireSessions | None = None,
) -> type[BaseHTTPRequestHandler]:
    """Cria o handler da API, com limite de fila e dependências injetadas."""
    if not token or max_pending < 1 or queue_wait_s < 0:
        raise ValueError("configuração da ponte inválida")
    expected = f"Bearer {token}".encode()
    pending = threading.BoundedSemaphore(max_pending)
    execution = threading.Lock()
    wire = sessions if sessions is not None else WireSessions(None)
    session_lock = threading.Lock()

    class Handler(BaseHTTPRequestHandler):
        """Atende `POST /v1/tasks` sem registrar dados do pedido ou do CLI."""

        timeout = 30

        def _send(self, status: int, payload: dict[str, Any]) -> None:
            data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_POST(self) -> None:  # noqa: N802
            """Valida, admite e executa uma tarefa."""
            if not hmac.compare_digest(self.headers.get("Authorization", "").encode(), expected):
                self._send(401, {"error": "não autorizado"})
                return
            if self.path == "/v1/sessions":
                self._session_request()
                return
            if self.path != "/v1/tasks":
                self._send(404, {"error": "rota desconhecida"})
                return
            if not pending.acquire(blocking=False):
                self._send(503, {"error": "ocupado"})
                return
            try:
                self._run_request()
            finally:
                pending.release()

        def do_GET(self) -> None:  # noqa: N802
            """Devolve somente agregados sanitizados de uso do Claude."""
            if not hmac.compare_digest(self.headers.get("Authorization", "").encode(), expected):
                self._send(401, {"error": "não autorizado"})
                return
            if self.path != "/usage":
                self._send(404, {"error": "rota desconhecida"})
                return
            limit = daily_limit()
            periods = summarize(USAGE_FILE)
            try:
                sessions_usage = wire.handle("usage")["text"]
            except WireError:
                sessions_usage = "Tokens sessões Wire: indisponível."
            self._send(
                200,
                {
                    "periods": periods,
                    "daily_limit_usd": limit,
                    "today_cost_usd": sum(row["cost_usd"] for row in periods["today"].values()),
                    "sessions": sessions_usage,
                },
            )

        def _session_request(self) -> None:
            """Sessões usam a autenticação da ponte, sem aceitar ids ou caminhos do cliente."""
            try:
                length = int(self.headers.get("Content-Length", ""))
                if not 0 < length <= MAX_BODY_BYTES:
                    raise ValueError
                data = json.loads(self.rfile.read(length))
                if not isinstance(data, dict) or set(data) - {"action", "name", "text", "expected"}:
                    raise ValueError
                action, name, text, target = (
                    data.get(key, "") for key in ("action", "name", "text", "expected")
                )
                if action not in {
                    "list",
                    "read",
                    "inspect",
                    "send",
                    "approve",
                    "reject",
                    "kill",
                    "usage",
                }:
                    raise ValueError
                if (
                    not all(isinstance(value, str) for value in (name, text, target))
                    or len(name) > 100
                    or len(text) > 2000
                    or len(target) > 64
                ):
                    raise ValueError
            except (ValueError, TypeError, UnicodeError):
                self._send(400, {"error": "pedido de sessão inválido"})
                return
            if not session_lock.acquire(blocking=False):
                self._send(503, {"error": "ocupado"})
                return
            try:
                try:
                    result = wire.handle(action, name, text, expected=target)
                except WireError as error:
                    result = {"text": str(error), "refused": True}
                self._send(200, result)
            finally:
                session_lock.release()

        def _run_request(self) -> None:
            started = time.monotonic()
            kind = "desconhecido"
            result = "recusada"
            try:
                try:
                    length = int(self.headers.get("Content-Length", ""))
                except ValueError:
                    self._send(411, {"error": "Content-Length obrigatório"})
                    return
                if not 0 < length <= MAX_BODY_BYTES:
                    self._send(413, {"error": "corpo vazio ou acima do limite"})
                    return
                try:
                    data = json.loads(self.rfile.read(length))
                    if not isinstance(data, dict):
                        raise ValueError
                    kind, prompt = data.get("kind"), data.get("prompt")
                    timeout_s = data.get("timeout_s", 300.0)
                    if (
                        kind not in TASK_KINDS
                        or not isinstance(prompt, str)
                        or len(prompt) > MAX_PROMPT_CHARS
                    ):
                        raise ValueError
                    if (
                        isinstance(timeout_s, bool)
                        or not isinstance(timeout_s, (int, float))
                        or not math.isfinite(timeout_s)
                        or timeout_s <= 0
                        or timeout_s > MAX_TIMEOUT_S
                    ):
                        raise ValueError
                    agent = data.get("agente", "") if kind == "consulta" else ""
                    if kind == "consulta" and agent not in AGENTS:
                        raise ValueError
                    model, effort = data.get("model", "sonnet"), data.get("effort", "medium")
                    if kind == "consulta" and (
                        model not in {"sonnet", "opus", "haiku"}
                        or effort not in {"low", "medium", "high"}
                    ):
                        raise ValueError
                    video_mode = data.get("video_mode", "claude") if kind == "video" else ""
                    if kind == "video" and video_mode not in {"claude", "gemma"}:
                        raise ValueError
                    request = TaskRequest(
                        kind, prompt, float(timeout_s), agent, model, effort, video_mode
                    )
                except (UnicodeError, json.JSONDecodeError, ValueError, TypeError):
                    self._send(400, {"error": "pedido inválido"})
                    return
                if not execution.acquire(timeout=queue_wait_s):
                    self._send(503, {"error": "ocupado"})
                    return
                try:
                    task_dir = out_root / str(uuid.uuid4())
                    task_dir.mkdir(parents=True, exist_ok=False)
                    task_result = run(request, task_dir)
                    files = []
                    for item in task_result.files[:MAX_FILES]:
                        raw_file_path = Path(item.path)
                        task_root = task_dir.resolve()
                        if raw_file_path.is_absolute():
                            file_path = raw_file_path.absolute()
                            if not file_path.is_relative_to(task_dir.absolute()):
                                raise ValueError("arquivo fora da tarefa")
                            path_to_check = file_path
                        else:
                            full_relative_path = raw_file_path.absolute()
                            file_path = (
                                full_relative_path
                                if full_relative_path.resolve(strict=False).is_relative_to(
                                    task_root
                                )
                                else (task_dir / raw_file_path).absolute()
                            )
                            path_to_check = file_path
                        if (
                            item.name != file_path.name
                            or file_path.suffix.lower() not in IMAGE_MIME_TYPES
                        ):
                            raise ValueError("arquivo fora da tarefa")
                        file_path = file_path.resolve(strict=True)
                        if not file_path.is_relative_to(task_root) or not file_path.is_file():
                            raise ValueError("arquivo fora da tarefa")
                        part = path_to_check
                        while True:
                            if part.exists() or part.is_symlink():
                                attributes = getattr(part.lstat(), "st_file_attributes", 0)
                                if part.is_symlink() or attributes & getattr(
                                    stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0
                                ):
                                    raise ValueError("arquivo com link")
                            if part.resolve() == task_root or part == part.parent:
                                break
                            part = part.parent
                        actual_size = file_path.stat().st_size
                        encoded = None
                        if actual_size <= MAX_FILE_BYTES:
                            with file_path.open("rb") as stream:
                                file_data = stream.read(MAX_FILE_BYTES + 1)
                            if len(file_data) <= MAX_FILE_BYTES:
                                encoded = base64.b64encode(file_data).decode("ascii")
                        files.append({"name": item.name, "path": str(file_path), "b64": encoded})
                    result = "ok"
                    response = (
                        200,
                        {
                            "text": task_result.text,
                            "files": files,
                            "model": task_result.model,
                            "effort": task_result.effort,
                            "usage": task_result.usage,
                            "cost_usd": task_result.cost_usd,
                            "video_mode": task_result.video_mode,
                            "video_tokens": task_result.video_tokens,
                            "video_seconds": task_result.video_seconds,
                            "video_warning": task_result.video_warning,
                            "fallback_notice": task_result.fallback_notice,
                        },
                    )
                finally:
                    execution.release()
                self._send(*response)
            except (ConnectionError, TimeoutError):
                result = "erro"
            except Exception:
                result = "erro"
                try:
                    self._send(500, {"error": "falha na tarefa"})
                except (ConnectionError, TimeoutError):
                    pass
            finally:
                LOGGER.info(
                    "ponte: kind=%s duracao=%.3f resultado=%s",
                    kind,
                    time.monotonic() - started,
                    result,
                )

        def log_message(self, format: str, *args: object) -> None:  # noqa: A002
            """Desativa logs padrão que podem conter dados da requisição."""

    return Handler


def _prune_old_tasks(out_root: Path) -> None:
    """Remove diretórios UUID de tarefas com mais de 24 horas."""
    cutoff = time.time() - 24 * 60 * 60
    for task_dir in out_root.iterdir():
        try:
            if task_dir.is_symlink():
                continue
            attributes = getattr(task_dir.lstat(), "st_file_attributes", 0)
            if attributes & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0):
                continue
            if not task_dir.is_dir():
                continue
            try:
                if str(uuid.UUID(task_dir.name)) != task_dir.name:
                    continue
            except ValueError:
                continue
            if task_dir.stat().st_mtime < cutoff:
                shutil.rmtree(task_dir)
        except OSError:
            LOGGER.warning("falha ao limpar diretório antigo da ponte")


def main() -> None:
    """Inicia a ponte usando as variáveis `BRIDGE_*`."""
    logging.basicConfig(level=logging.INFO)
    host = os.environ.get("BRIDGE_HOST", "").strip()
    if not host:
        raise SystemExit("BRIDGE_HOST obrigatório")
    token_file = os.environ.get("BRIDGE_TOKEN_FILE", "").strip()
    if not token_file:
        raise SystemExit("BRIDGE_TOKEN_FILE obrigatório")
    token = Path(token_file).read_text(encoding="utf-8").strip()
    if not token:
        raise SystemExit("token da ponte vazio")
    port = int(os.environ.get("BRIDGE_PORT", "8082"))
    out_root = Path(os.environ.get("BRIDGE_OUT_DIR", "var/ponte/saida")).resolve()
    if out_root != IMAGE_ROOT:
        raise SystemExit("BRIDGE_OUT_DIR deve resolver para IMAGE_ROOT")
    out_root.mkdir(parents=True, exist_ok=True)
    _prune_old_tasks(out_root)
    from central_ia.bridge_runners import dispatch

    httpd = ThreadingHTTPServer(
        (host, port), make_handler(dispatch, token, out_root, sessions=load_sessions())
    )
    httpd.daemon_threads = True
    LOGGER.info("ponte ouvindo em %s:%d", host, port)
    httpd.serve_forever()


if __name__ == "__main__":
    main()
