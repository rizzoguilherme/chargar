"""Voz ElevenLabs com cliente HTTP falso: chave, voz, erro, teto, cota e sigilo da chave."""

import json
import logging

import pytest

from central_ia.agent_chat import ChatError
from central_ia.elevenlabs_tts import MAX_CHARS, ElevenLabsTts
from central_ia.mcp_budget import BudgetExceeded, MonthlyBudget

_KEY = "-".join(["sintetica", "chave", "nao", "real"])
_OPUS = b"OggS" + bytes(24) + b"OpusHead" + bytes(30)
_VOICES = {
    "voices": [{"name": "Rachel", "voice_id": "aaa"}, {"name": "Jarvis fake", "voice_id": "jv1"}]
}


class _Http:
    """Conexão falsa: registra as chamadas e responde conforme a rota."""

    def __init__(self, voices=_VOICES, status=200, audio=_OPUS):
        self.voices, self.status, self.audio, self.calls = voices, status, audio, []

    def __call__(self):
        return self

    def request(self, method, path, body, headers):
        self.calls.append((method, path, body, headers))
        self._path = path

    def getresponse(self):
        return self

    def read(self, size=-1):
        if self._path.startswith("/v1/voices"):
            return json.dumps(self.voices).encode()
        return self.audio

    def close(self):
        pass

    @property
    def speech_calls(self):
        return [call for call in self.calls if call[0] == "POST"]


def _tts(tmp_path, http=None, values=None, limit=25000):
    budget = MonthlyBudget(tmp_path / "budget.json", {"elevenlabs": limit})
    values = {"ELEVENLABS_API_KEY": _KEY} if values is None else values
    http = http or _Http()
    return ElevenLabsTts(values, budget, voice_file=tmp_path / "voice.txt", connect=http), http


def test_speaks_with_jarvis_voice_and_saves_only_the_voice_id(tmp_path):
    tts, http = _tts(tmp_path)
    assert tts.speak("olá") == _OPUS
    method, path, body, headers = http.speech_calls[0]
    assert path.startswith("/v1/text-to-speech/jv1?output_format=opus_")
    assert json.loads(body)["language_code"] == "pt"
    assert headers["xi-api-key"] == _KEY
    assert (tmp_path / "voice.txt").read_text() == "jv1"
    assert _KEY not in (tmp_path / "voice.txt").read_text()
    tts.speak("de novo")
    assert len([c for c in http.calls if c[1] == "/v1/voices"]) == 1


def test_missing_key_disables_voice_without_network(tmp_path):
    tts, http = _tts(tmp_path, values={})
    assert not tts.enabled
    with pytest.raises(ChatError):
        tts.speak("olá")
    assert http.calls == []


def test_key_file_format(tmp_path):
    key_file = tmp_path / "eleven.env"
    key_file.write_text(f"OUTRA=x\nELEVENLABS_API_KEY={_KEY}\n", encoding="utf-8")
    tts, http = _tts(tmp_path, values={"CHARGAR_ELEVENLABS_KEY_FILE": str(key_file)})
    assert tts.enabled
    tts.speak("olá")
    assert http.calls[0][3]["xi-api-key"] == _KEY
    missing, _ = _tts(tmp_path, values={"CHARGAR_ELEVENLABS_KEY_FILE": str(tmp_path / "nao")})
    assert not missing.enabled


def test_missing_voice_means_text_only(tmp_path):
    tts, http = _tts(tmp_path, http=_Http(voices={"voices": [{"name": "Rachel", "voice_id": "a"}]}))
    with pytest.raises(ChatError):
        tts.speak("olá")
    assert http.speech_calls == []


@pytest.mark.parametrize("failure", ["status", "format"])
def test_api_error_or_bad_audio_means_text_only(tmp_path, failure):
    http = _Http(voices=_VOICES, status=500) if failure == "status" else _Http(audio=b"ID3mp3")
    tts, _ = _tts(tmp_path, http=http, values={"ELEVENLABS_VOICE_ID": "jv1"})
    with pytest.raises(ChatError):
        tts.speak("olá")


def test_character_ceiling_and_monthly_budget(tmp_path):
    tts, http = _tts(tmp_path, limit=10)
    with pytest.raises(ChatError):
        tts.speak("x" * (MAX_CHARS + 1))
    tts.speak("123456")
    with pytest.raises(ChatError):
        tts.speak("1234567")  # 6 + 7 > 10
    assert len(http.speech_calls) == 1
    with pytest.raises(BudgetExceeded):
        MonthlyBudget(tmp_path / "b2.json", {"elevenlabs": 5}).charge("elevenlabs", 6)


def test_key_never_appears_in_logs_or_errors(tmp_path, caplog):
    caplog.set_level(logging.DEBUG)
    http = _Http(status=401)
    tts, _ = _tts(
        tmp_path, http=http, values={"ELEVENLABS_API_KEY": _KEY, "ELEVENLABS_VOICE_ID": "jv1"}
    )
    with pytest.raises(ChatError) as error:
        tts.speak("olá")
    assert _KEY not in str(error.value) and _KEY not in caplog.text
    key_file = tmp_path / "ilegivel"
    key_file.mkdir()
    _tts(tmp_path, values={"CHARGAR_ELEVENLABS_KEY_FILE": str(key_file)})
    assert _KEY not in caplog.text
