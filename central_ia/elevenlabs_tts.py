"""Voz das respostas pela ElevenLabs (exceção autorizada em docs/seguranca-excecoes.md); sem fallback local."""

from __future__ import annotations

import http.client
import json
import logging
from collections.abc import Callable, Mapping
from pathlib import Path
from urllib.parse import quote

from central_ia.agent_chat import ChatError
from central_ia.mcp_budget import BudgetExceeded, MonthlyBudget
from central_ia.tts_server import MAX_AUDIO

_LOGGER = logging.getLogger(__name__)
_HOST = "api.elevenlabs.io"
_KEY_NAME = "ELEVENLABS_API_KEY"
BUDGET_NAME = "elevenlabs"
MAX_CHARS = 1500  # teto por resposta; acima disso a resposta sai só em texto
MONTHLY_CHARS = 25000  # o plano tem 30000 créditos; sobra margem para testes
_MODEL = "eleven_flash_v2_5"  # multilíngue, inclui português; language_code fixa "pt"
_FORMAT = "opus_48000_32"  # Ogg/Opus, o que o sendVoice do Telegram exige
VOICE_NAME = "jarvis"
VOICE_ID_FILE = Path("var/elevenlabs-voice-id.txt")
BUDGET_FILE = Path("var/voice-budget.json")


def _read_key(values: Mapping[str, str]) -> str:
    """Lê a chave do ambiente ou de `CHARGAR_ELEVENLABS_KEY_FILE` (`ELEVENLABS_API_KEY=valor`)."""
    key = values.get(_KEY_NAME, "").strip()
    path = values.get("CHARGAR_ELEVENLABS_KEY_FILE", "").strip()
    if not key and path:
        try:
            for line in Path(path).read_text(encoding="utf-8").splitlines():
                name, _, value = line.partition("=")
                if name.strip() == _KEY_NAME:
                    key = value.strip().strip("\"'")
        except (OSError, UnicodeError):
            _LOGGER.warning("arquivo da chave ElevenLabs ilegível; voz desligada")
    return key if key.isascii() and key.isprintable() and " " not in key else ""


class ElevenLabsTts:
    """Mesma interface do TTS local: `enabled` e `speak(texto) -> Ogg/Opus`."""

    def __init__(
        self,
        values: Mapping[str, str],
        budget: MonthlyBudget,
        *,
        voice_file: Path = VOICE_ID_FILE,
        connect: Callable[[], http.client.HTTPSConnection] | None = None,
    ) -> None:
        """Fica desligado sem chave; `connect` existe para testes com cliente HTTP falso."""
        self._key = _read_key(values)
        self.enabled = bool(self._key)
        self._budget = budget
        self._voice_file = voice_file
        self._voice_id = values.get("ELEVENLABS_VOICE_ID", "").strip()
        self._connect = connect or (lambda: http.client.HTTPSConnection(_HOST, timeout=30))

    def speak(self, text: str) -> bytes:
        """Sintetiza `text`; qualquer falha vira `ChatError` e a resposta segue só em texto."""
        if not self.enabled:
            raise ChatError("Voz ElevenLabs desativada")
        if not isinstance(text, str) or not text.strip() or len(text) > MAX_CHARS:
            raise ChatError("Texto vazio ou acima do teto de voz")
        voice = self._voice()
        try:
            self._budget.charge(BUDGET_NAME, len(text))
        except (BudgetExceeded, ValueError):
            raise ChatError("Cota mensal de voz esgotada") from None
        body = json.dumps({"text": text, "model_id": _MODEL, "language_code": "pt"}).encode()
        audio = self._request(
            "POST", f"/v1/text-to-speech/{quote(voice, safe='')}?output_format={_FORMAT}", body
        )
        if not audio.startswith(b"OggS") or b"OpusHead" not in audio[:256]:
            raise ChatError("Resposta de voz inválida")
        return audio

    def _voice(self) -> str:
        """Usa o id configurado ou guardado; senão procura a voz Jarvis e grava o id."""
        if not self._voice_id and self._voice_file.exists():
            self._voice_id = self._voice_file.read_text(encoding="utf-8").strip()
        if not self._voice_id:
            try:
                listing = json.loads(self._request("GET", "/v1/voices", None))
            except ValueError:
                raise ChatError("Lista de vozes inválida") from None
            voices = listing.get("voices", []) if isinstance(listing, dict) else []
            for voice in voices:
                name = voice.get("name") if isinstance(voice, dict) else None
                voice_id = voice.get("voice_id") if isinstance(voice, dict) else None
                if (
                    isinstance(name, str)
                    and VOICE_NAME in name.lower()
                    and isinstance(voice_id, str)
                    and voice_id.isalnum()
                ):
                    self._voice_id = voice_id
                    self._voice_file.parent.mkdir(parents=True, exist_ok=True)
                    self._voice_file.write_text(voice_id, encoding="utf-8")
                    break
        if not self._voice_id.isalnum():
            self._voice_id = ""
            raise ChatError("Voz Jarvis não encontrada na ElevenLabs")
        return self._voice_id

    def _request(self, method: str, path: str, body: bytes | None) -> bytes:
        """Uma chamada HTTPS sem redirect; status, tamanho e rede viram erro sem detalhes."""
        connection = self._connect()
        try:
            headers = {"xi-api-key": self._key, "Content-Type": "application/json"}
            connection.request(method, path, body, headers)
            response = connection.getresponse()
            data = response.read(MAX_AUDIO + 1)
            if response.status != 200 or len(data) > MAX_AUDIO:
                raise ChatError(f"ElevenLabs recusou a chamada (HTTP {response.status})")
            return data
        except (OSError, http.client.HTTPException):
            raise ChatError("ElevenLabs indisponível") from None
        finally:
            connection.close()
