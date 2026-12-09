"""Cliente de voz somente local; sem proxy, redirecionamento ou fallback de nuvem."""

from __future__ import annotations

import http.client
import json
from pathlib import Path
from typing import Mapping
from urllib.parse import urlsplit

from central_ia.agent_chat import ChatError
from central_ia.telegram_media import local_url
from central_ia.tts_server import MAX_AUDIO, validate_text


class LocalTts:
    """Mantém TTS desligado sem CHARGAR_TTS_URL e exige token em arquivo se ligado."""

    def __init__(self, values: Mapping[str, str]) -> None:
        """Valida destino e configuração sem expor o token."""
        url = values.get("CHARGAR_TTS_URL", "").strip()
        self.enabled = bool(url)
        self._url = local_url(url) if url else ""
        token_file = values.get("CHARGAR_TTS_TOKEN_FILE", "").strip()
        if url and not token_file:
            raise ValueError("CHARGAR_TTS_TOKEN_FILE obrigatório com CHARGAR_TTS_URL")
        self._token = Path(token_file).read_text(encoding="utf-8").strip() if url else ""
        if url and (not self._token or "\n" in self._token or "\r" in self._token):
            raise ValueError("token TTS inválido")

    def speak(self, text: str) -> bytes:
        """Pede Ogg/Opus em RAM, com limite de leitura e timeout; não segue redirects."""
        if not self.enabled:
            raise ChatError("TTS local desativado")
        validate_text(text)
        parts = urlsplit(self._url)
        factory = (
            http.client.HTTPSConnection if parts.scheme == "https" else http.client.HTTPConnection
        )
        connection = factory(parts.netloc, timeout=60)
        try:
            connection.request(
                "POST",
                "/v1/audio/speech",
                json.dumps({"input": text}).encode(),
                {"Authorization": f"Bearer {self._token}", "Content-Type": "application/json"},
            )
            response = connection.getresponse()
            audio = response.read(MAX_AUDIO + 1)
            if (
                response.status != 200
                or len(audio) > MAX_AUDIO
                or response.getheader("Content-Type") != "audio/ogg"
                or not audio.startswith(b"OggS")
                or b"OpusHead" not in audio[:256]
            ):
                raise ChatError("Resposta TTS inválida")
            return audio
        except (OSError, http.client.HTTPException):
            raise ChatError("TTS local indisponível") from None
        finally:
            connection.close()
