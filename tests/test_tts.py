"""TTS local: autenticação, limites, áudio Opus e uso explícito pelo dono."""

import http.client
import json
import threading
from http.server import ThreadingHTTPServer
from unittest.mock import Mock

import pytest

from tests.test_telegram import _client
from tests.test_telegram_runtime import _ENV, _OWNER, _update

_OPUS = b"OggS" + bytes(24) + b"OpusHead" + bytes(30)
_TOKEN = "-".join(["synthetic", "tts"])


def test_send_voice_uses_ogg_opus_and_rejects_other_bytes():
    from central_ia.telegram import TelegramError

    client, seen = _client({"ok": True, "result": {"message_id": 2}})
    assert client.send_voice(str(_OWNER), _OPUS) == 2
    request = seen[0][0]
    assert request.path.endswith("/sendVoice")
    assert b'name="voice"; filename="resposta.ogg"' in request.data
    assert b"audio/ogg" in request.data and _OPUS in request.data
    for data in (b"RIFF", b"OggSvorbis", b"", _OPUS * 40000):
        with pytest.raises(TelegramError):
            client.send_voice(str(_OWNER), data)
    assert len(seen) == 1


@pytest.fixture
def tts_server():
    from central_ia.tts_server import make_handler

    synthesize = Mock(return_value=_OPUS)
    server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(synthesize, _TOKEN))
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    yield server.server_port, synthesize
    server.shutdown()
    server.server_close()
    worker.join()


def _post(port, payload, token=_TOKEN, path="/v1/audio/speech"):
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=3)
    try:
        connection.request(
            "POST",
            path,
            json.dumps(payload).encode(),
            {"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
        )
        response = connection.getresponse()
        return response.status, response.read()
    finally:
        connection.close()


def test_tts_server_authenticates_and_validates_before_synthesis(tts_server):
    port, synthesize = tts_server
    assert _post(port, {"input": "olá"}, token=_TOKEN + "wrong")[0] == 401
    assert _post(port, {"input": "olá"}, path="/other")[0] == 404
    for data in ({}, [], {"input": ""}, {"input": 1}, {"input": "x" * 2001}):
        assert _post(port, data)[0] == 400
    synthesize.assert_not_called()
    assert _post(port, {"input": "olá"}) == (200, _OPUS)
    synthesize.assert_called_once_with("olá")


def test_tts_server_hides_internal_failure(tts_server, caplog):
    port, synthesize = tts_server
    synthesize.side_effect = RuntimeError("texto e token privados")
    status, body = _post(port, {"input": "olá"})
    assert status == 500
    assert b"privados" not in body
    assert "texto e token privados" not in caplog.text


def test_sapi_rejects_oversized_text_before_starting_process(monkeypatch):
    from central_ia.tts_server import sapi_synthesize

    run = Mock()
    monkeypatch.setattr("central_ia.tts_server.asyncio.create_subprocess_exec", run)
    with pytest.raises(ValueError):
        sapi_synthesize("x" * 2001)
    run.assert_not_called()


def test_tts_client_reads_only_local_authenticated_opus(tts_server, tmp_path):
    from central_ia.tts_client import LocalTts
    from central_ia.agent_chat import ChatError

    port, synthesize = tts_server
    key = tmp_path / "tts.key"
    key.write_text(_TOKEN, encoding="utf-8")
    values = {"CHARGAR_TTS_URL": f"http://127.0.0.1:{port}", "CHARGAR_TTS_TOKEN_FILE": str(key)}
    assert LocalTts(values).speak("olá") == _OPUS
    synthesize.return_value = b"not audio"
    with pytest.raises(ChatError):
        LocalTts(values).speak("olá")
    with pytest.raises(ChatError):
        LocalTts({**values, "CHARGAR_TTS_URL": "https://example.com"})
    with pytest.raises(ValueError):
        LocalTts({"CHARGAR_TTS_URL": values["CHARGAR_TTS_URL"]})


@pytest.mark.parametrize(
    "kind", ["text", "request", "voice", "quoted-request", "tts-failure", "symbols"]
)
def test_runtime_speaks_only_for_owner_audio_or_explicit_request(kind, monkeypatch, caplog):
    from central_ia.telegram import TelegramClient
    from central_ia.telegram_runtime import build_poller

    client = Mock(spec=TelegramClient)
    tts = Mock()
    tts.speak.return_value = _OPUS
    conversation = Mock()
    answer = "A & B < C" if kind == "symbols" else "resposta"
    conversation.reply.return_value = answer
    conversation.last_stats = {"rounds": 1, "discovery_s": 0, "model_s": 0, "tools_s": 0}
    media = Mock()
    media.transcribe.return_value = "transcrição"
    monkeypatch.setattr("central_ia.telegram_runtime.TelegramClient", lambda config: client)
    monkeypatch.setattr(
        "central_ia.telegram_runtime._build_conversation", lambda *args: conversation
    )
    monkeypatch.setattr("central_ia.telegram_runtime.ElevenLabsTts", lambda *args: tts)
    monkeypatch.setattr("central_ia.telegram_runtime.LocalMedia", lambda values: media)
    monkeypatch.setattr(
        "central_ia.telegram_runtime.download_media", lambda *args: ("audio", b"x", "x")
    )
    update = _update(
        1, "responda em áudio: olá" if kind in {"request", "tts-failure", "symbols"} else "olá"
    )
    if kind == "voice":
        del update["message"]["text"]
        update["message"]["voice"] = {}
    if kind == "quoted-request":
        update["message"]["reply_to_message"] = {"text": "responda em áudio"}
    client.get_updates.return_value = [update]
    if kind == "tts-failure":
        tts.speak.side_effect = RuntimeError("conteúdo privado")
    poller = build_poller({**_ENV, "OMNIROUTE_MODEL": "mcp-codemode"})
    poller.poll_once()
    client.send_message.assert_called_with(str(_OWNER), answer)
    if kind in {"request", "voice", "symbols"}:
        tts.speak.assert_called_once_with(answer)
        client.send_voice.assert_called_once_with(str(_OWNER), _OPUS)
    elif kind == "tts-failure":
        tts.speak.assert_called_once_with("resposta")
        client.send_voice.assert_not_called()
        assert "conteúdo privado" not in caplog.text
    else:
        tts.speak.assert_not_called()
        client.send_voice.assert_not_called()


@pytest.mark.parametrize(
    "text",
    [
        "mas fala que me ama em áudio",
        "manda um áudio pra mim",
        "mande áudio dizendo oi",
        "responda por voz",
        "responda em áudio",
    ],
)
def test_pedidos_naturais_de_voz_sao_reconhecidos(text):
    from central_ia.telegram_runtime import _VOICE_REQUEST

    assert _VOICE_REQUEST.search(text)


@pytest.mark.parametrize(
    "text", ["transcreva o áudio que mandei", "que horas são?", "o vídeo tem áudio ruim"]
)
def test_texto_comum_nao_pede_voz(text):
    from central_ia.telegram_runtime import _VOICE_REQUEST

    assert not _VOICE_REQUEST.search(text)
