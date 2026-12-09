"""Servidor HTTP de transcrição local (Whisper) para o áudio do Chargar.

Fala o contrato mínimo da OpenAI: ``POST /v1/audio/transcriptions`` (multipart ``file``) e
responde ``{"text": ...}``. Roda no PC, na CPU (int8), com pesos locais e sem nenhuma rota de
nuvem. Atende com threads (cliente lento não trava os outros), mas transcreve uma por vez, como o
servidor de modelo local.
"""

from __future__ import annotations

import hmac
import io
import json
import logging
import threading
import os
from collections.abc import Callable
from email.parser import BytesParser
from email.policy import HTTP
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any


LOGGER = logging.getLogger(__name__)

MAX_AUDIO_BYTES = 10 * 1024 * 1024  # igual ao limite de áudio do cliente (telegram_media)
MAX_BODY_BYTES = MAX_AUDIO_BYTES + 64 * 1024  # folga para os cabeçalhos multipart
MAX_AUDIO_SECONDS = 300
SOCKET_TIMEOUT_S = 30
MAX_PENDING = 4
QUEUE_WAIT_S = 120.0
MODEL_NAME = "large-v3-turbo"
Transcriber = Callable[[bytes], str]


class AsrError(ValueError):
    """Pedido de transcrição inválido (vira HTTP 400)."""


def extract_file(content_type: str, body: bytes) -> bytes:
    """Devolve os bytes do campo multipart ``file``; recusa pedido sem ele."""
    if not content_type.lower().startswith("multipart/form-data"):
        raise AsrError("esperado multipart/form-data")
    message = BytesParser(policy=HTTP).parsebytes(
        b"Content-Type: " + content_type.encode("latin-1") + b"\r\n\r\n" + body
    )
    for part in message.iter_parts():
        if part.get_param("name", header="content-disposition") == "file":
            data = part.get_payload(decode=True)
            if data:
                return data
    raise AsrError("campo 'file' ausente ou vazio")


def check_duration(audio: bytes) -> None:
    """Recusa áudio de mais de MAX_AUDIO_SECONDS, contando o que de fato decodifica.

    A duração declarada no contêiner não vale: um FLAC pode declarar 1 s e decodificar minutos.
    """
    import av  # só aqui: dependência do faster-whisper

    seconds = 0.0
    try:
        with av.open(io.BytesIO(audio)) as container:
            stream = container.streams.audio[0]
            for frame in container.decode(stream):
                seconds += frame.samples / frame.sample_rate
                if seconds > MAX_AUDIO_SECONDS:
                    raise AsrError(f"duração fora do limite de {MAX_AUDIO_SECONDS} s")
    except (av.error.FFmpegError, IndexError) as error:
        raise AsrError("áudio ilegível") from error
    if seconds <= 0:
        raise AsrError("áudio vazio")


def whisper_transcriber(model_dir: str | None = None) -> Transcriber:
    """Transcritor faster-whisper na CPU, só com pesos locais; o modelo carrega no 1º uso."""
    state: dict[str, Any] = {}

    def transcribe(audio: bytes) -> str:
        check_duration(audio)
        if "model" not in state:
            from faster_whisper import WhisperModel  # só aqui: o import é pesado

            state["model"] = WhisperModel(
                model_dir or MODEL_NAME,
                device="cpu",
                compute_type="int8",
                cpu_threads=int(os.environ.get("ASR_THREADS", "4")),
                local_files_only=True,
            )
        segments, _ = state["model"].transcribe(io.BytesIO(audio), language="pt", beam_size=1)
        return " ".join(segment.text.strip() for segment in segments).strip()

    return transcribe


def make_handler(
    transcribe: Transcriber,
    token: str,
    *,
    max_pending: int = MAX_PENDING,
    queue_wait_s: float = QUEUE_WAIT_S,
) -> type[BaseHTTPRequestHandler]:
    """Cria o tratador HTTP ligado ao *transcribe* dado (trocável nos testes) e ao *token* Bearer."""
    if not token:
        raise ValueError("token obrigatório")
    expected = f"Bearer {token}".encode()
    busy = threading.Lock()  # uma transcrição por vez; cliente lento só ocupa a própria thread
    pending = threading.BoundedSemaphore(max_pending)

    class Handler(BaseHTTPRequestHandler):
        """Aceita só ``POST /v1/audio/transcriptions`` com o token certo."""

        timeout = SOCKET_TIMEOUT_S  # cliente parado não prende o servidor de uma requisição só

        def _send(self, status: int, payload: dict[str, str]) -> None:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self) -> None:  # noqa: N802 - nome fixado pelo http.server
            """Transcreve o áudio do pedido; erros de entrada viram 400, falhas internas 500."""
            given = self.headers.get("Authorization", "").encode()
            if not hmac.compare_digest(given, expected):  # antes de ler o corpo
                self._send(401, {"error": "não autorizado"})
                return
            if self.path != "/v1/audio/transcriptions":
                self._send(404, {"error": "rota desconhecida"})
                return
            if not pending.acquire(blocking=False):
                self._send(503, {"error": "ocupado"})
                return
            try:
                self._transcribe_request()
            except (ConnectionError, TimeoutError) as error:
                LOGGER.info("conexão ASR encerrada: %s", type(error).__name__)
            finally:
                pending.release()

        def _transcribe_request(self) -> None:
            try:
                length = int(self.headers.get("Content-Length", ""))
            except ValueError:
                self._send(411, {"error": "Content-Length obrigatório"})
                return
            if not 0 < length <= MAX_BODY_BYTES:
                self._send(413, {"error": "corpo vazio ou acima do limite"})
                return
            body = self.rfile.read(length)
            try:
                audio = extract_file(self.headers.get("Content-Type", ""), body)
                if len(audio) > MAX_AUDIO_BYTES:
                    raise AsrError("áudio acima do limite")
                if not busy.acquire(timeout=queue_wait_s):
                    self._send(503, {"error": "ocupado"})
                    return
                try:
                    text = transcribe(audio)
                finally:
                    busy.release()
            except AsrError as error:
                self._send(400, {"error": str(error)})
            except Exception as error:
                LOGGER.error("falha ao transcrever: %s", type(error).__name__)  # sem detalhes
                self._send(500, {"error": "falha ao transcrever"})
            else:
                LOGGER.info("transcrição de %d bytes: %d caracteres", len(audio), len(text))
                self._send(200, {"text": text})

        def log_message(self, format: str, *args: object) -> None:  # noqa: A002
            """Silencia o log por requisição do http.server (usamos ``logging``)."""

    return Handler


def main() -> None:
    """Sobe o servidor em ``ASR_HOST:ASR_PORT`` (sem padrão de host: exige o IP explícito)."""
    logging.basicConfig(level=logging.INFO)
    host = os.environ.get("ASR_HOST", "").strip()
    if not host:
        raise SystemExit("ASR_HOST obrigatório (IP da Tailscale do PC)")
    port = int(os.environ.get("ASR_PORT", "8081"))
    token_file = os.environ.get("ASR_TOKEN_FILE", "").strip()
    if not token_file:
        raise SystemExit("ASR_TOKEN_FILE obrigatório (arquivo com o token Bearer)")
    token = Path(token_file).read_text(encoding="utf-8").strip()
    handler = make_handler(whisper_transcriber(os.environ.get("ASR_MODEL_DIR")), token)
    server = ThreadingHTTPServer((host, port), handler)
    server.daemon_threads = True
    LOGGER.info("ASR local ouvindo em %s:%d", host, port)
    server.serve_forever()


if __name__ == "__main__":
    main()
