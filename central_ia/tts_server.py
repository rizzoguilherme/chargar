"""TTS local autenticado: SAPI pt-BR para WAV temporário, PyAV/libopus para Ogg em RAM."""

from __future__ import annotations

import hmac
import asyncio
import io
import json
import logging
import os
import threading
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory

_LOGGER = logging.getLogger(__name__)
MAX_TEXT = 2000
MAX_AUDIO = 2 * 1024 * 1024


def validate_text(text: object) -> str:
    """Aceita apenas texto não vazio e limitado para síntese local."""
    if not isinstance(text, str) or not text.strip() or len(text) > MAX_TEXT:
        raise ValueError("texto vazio ou acima do limite")
    return text


def sapi_synthesize(text: str) -> bytes:
    """Sintetiza sem shell ou rede; limpa o WAV mesmo em caso de erro ou timeout."""
    import av

    validate_text(text)
    repository = Path(__file__).resolve().parent.parent
    with TemporaryDirectory(prefix="chargar-tts-") as directory:
        wav = Path(directory) / "speech.wav"

        async def write_wav() -> None:
            process = await asyncio.create_subprocess_exec(
                "C:/Windows/System32/WindowsPowerShell/v1.0/powershell.exe",
                "-NoProfile",
                "-NonInteractive",
                "-File",
                "scripts/tts-sapi.ps1",
                cwd=repository,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL,
            )
            try:
                await asyncio.wait_for(
                    process.communicate(json.dumps({"text": text, "output": str(wav)}).encode()),
                    timeout=45,
                )
            except TimeoutError:
                process.kill()
                await process.communicate()
                raise
            if process.returncode != 0:
                raise RuntimeError("síntese SAPI indisponível")

        asyncio.run(write_wav())
        output = io.BytesIO()
        with av.open(str(wav)) as source, av.open(output, mode="w", format="ogg") as target:
            stream = target.add_stream("libopus", rate=48000)
            stream.layout = "mono"
            stream.format = "s16"
            stream.bit_rate = 32000
            resampler = av.AudioResampler(format="s16", layout="mono", rate=48000)
            for frame in source.decode(audio=0):
                for converted in resampler.resample(frame):
                    for packet in stream.encode(converted):
                        target.mux(packet)
            for converted in resampler.resample(None):
                for packet in stream.encode(converted):
                    target.mux(packet)
            for packet in stream.encode(None):
                target.mux(packet)
        audio = output.getvalue()
    if len(audio) > MAX_AUDIO:
        raise ValueError("áudio acima do limite")
    return audio


def make_handler(synthesize: Callable[[str], bytes], token: str) -> type[BaseHTTPRequestHandler]:
    """Cria endpoint Bearer com limite de corpo, fila limitada e erros sanitizados."""
    if not token:
        raise ValueError("token obrigatório")
    expected = f"Bearer {token}".encode()
    busy = threading.Lock()
    pending = threading.BoundedSemaphore(4)

    class Handler(BaseHTTPRequestHandler):
        """Aceita somente POST /v1/audio/speech e devolve audio/ogg."""

        timeout = 15

        def _send(self, status: int, body: bytes, content_type: str = "text/plain") -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self) -> None:  # noqa: N802 - protocolo do http.server
            """Autentica antes de ler; nenhum texto ou token entra em logs."""
            if not hmac.compare_digest(self.headers.get("Authorization", "").encode(), expected):
                self._send(401, b"nao autorizado")
                return
            if self.path != "/v1/audio/speech":
                self._send(404, b"rota desconhecida")
                return
            if not pending.acquire(blocking=False):
                self._send(503, b"ocupado")
                return
            try:
                self._speech()
            finally:
                pending.release()

        def _speech(self) -> None:
            try:
                length = int(self.headers.get("Content-Length", ""))
                if not 0 < length <= 16384:
                    self._send(413, b"corpo acima do limite")
                    return
                payload = json.loads(self.rfile.read(length))
                text = validate_text(payload.get("input") if isinstance(payload, dict) else None)
            except (ValueError, UnicodeError):
                self._send(400, b"pedido invalido")
                return
            if not busy.acquire(timeout=45):
                self._send(503, b"ocupado")
                return
            try:
                audio = synthesize(text)
                if not isinstance(audio, bytes) or not 0 < len(audio) <= MAX_AUDIO:
                    raise ValueError("audio invalido")
            except Exception as error:
                _LOGGER.warning("falha no TTS local: %s", type(error).__name__)
                self._send(500, b"sintese indisponivel")
            else:
                self._send(200, audio, "audio/ogg")
            finally:
                busy.release()

        def log_message(self, format: str, *args: object) -> None:
            """Silencia o log HTTP; nunca registra corpo ou Authorization."""

    return Handler


def main() -> None:
    """Inicia o TTS somente com host e arquivo de token explícitos do operador."""
    host, token_file = os.environ.get("TTS_HOST", ""), os.environ.get("TTS_TOKEN_FILE", "")
    if not host or not token_file:
        raise SystemExit("TTS_HOST e TTS_TOKEN_FILE obrigatórios")
    from central_ia.telegram_media import local_url

    local_url(f"http://{host}")
    handler = make_handler(sapi_synthesize, Path(token_file).read_text(encoding="utf-8").strip())
    server = ThreadingHTTPServer((host, int(os.environ.get("TTS_PORT", "8083"))), handler)
    server.daemon_threads = True
    logging.basicConfig(level=logging.INFO)
    server.serve_forever()


if __name__ == "__main__":
    main()
