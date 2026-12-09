"""Mídia com fronteiras falsas: limites, destino local e confirmação só por texto."""

import io
import json
from pathlib import Path
from tests.test_write_gate import _approval_update

from unittest.mock import Mock, patch

import pytest

from central_ia.agent_chat import ChatClient, ChatError, Conversation
from central_ia.telegram import (
    TelegramClient,
    TelegramConfig,
    TelegramError,
    TelegramPoller,
    extract_owner_media,
)
from central_ia.telegram_media import LocalMedia, download_media, local_url
from central_ia.telegram_runtime import build_poller
from central_ia.write_gate import WriteGate
from tests.test_gru_message import MESSAGE

_OWNER = 1234567
_ENV = {"TELEGRAM_BOT_TOKEN": "123456789:" + "A" * 35, "TELEGRAM_OWNER_ID": str(_OWNER)}
_JPEG = b"\xff\xd8\xffimage"
_OGG = b"OggSvoice"


def _update(number, kind, *, caption="", owner=_OWNER):
    data = {"file_id": "test-file", "file_size": 8, "mime_type": "audio/ogg"}
    value = [data] if kind == "photo" else data
    return {
        "update_id": number,
        "message": {
            "from": {"id": owner},
            "chat": {"id": owner, "type": "private"},
            kind: value,
            "caption": caption,
        },
    }


@pytest.mark.parametrize(
    "url",
    [
        "http://example.org",
        "http://8.8.8.8",
        "http://169.254.169.254",
        "http://100.63.0.1",
        "ftp://127.0.0.1",
        "http://u:p@127.0.0.1",
        "http://127.0.0.1/path",
        "http://127.0.0.1?q=1",
        "http://127.0.0.1:0",
        "http://127.0.0.1:bad",
        "http://127.0.0.1#fragment",
    ],
)
def test_remote_or_ambiguous_media_urls_are_refused(url):
    with pytest.raises(ChatError):
        local_url(url)


@pytest.mark.parametrize(
    "url", ["http://127.0.0.1:8080", "http://192.168.1.2:8080", "http://[::1]:8080"]
)
def test_explicit_local_urls_are_accepted(url):
    assert local_url(url) == url


def _response(data, status=200):
    response = io.BytesIO(data)
    response.status = status
    return response


@pytest.mark.parametrize(
    "path",
    [
        "../secret",
        "photos/../secret",
        "https://evil/file",
        "//evil/a",
        "photos/a?x=1",
        "photos/a#x",
    ],
)
def test_telegram_file_path_never_redirects_or_traverses(path):
    opener = Mock(
        return_value=_response(
            json.dumps(
                {
                    "ok": True,
                    "result": {
                        "file_path": path,
                        "file_size": 8,
                    },
                }
            ).encode()
        )
    )
    client = TelegramClient(TelegramConfig(_ENV["TELEGRAM_BOT_TOKEN"], _OWNER), opener=opener)
    with pytest.raises(TelegramError):
        client.download_file("file", 8)
    assert opener.call_count == 1


@pytest.mark.parametrize(
    "size,body,status",
    [(8, _JPEG, 200), (8, b"x" * 9, 200), (9, b"x" * 9, 200), (8, b"", 200), (8, _JPEG, 302)],
)
def test_download_checks_size_status_and_closes_responses(size, body, status):
    metadata = _response(
        json.dumps(
            {
                "ok": True,
                "result": {
                    "file_path": "photos/file.jpg",
                    "file_size": size,
                },
            }
        ).encode()
    )
    response = _response(body, status)
    opener = Mock(side_effect=[metadata, response])
    client = TelegramClient(TelegramConfig(_ENV["TELEGRAM_BOT_TOKEN"], _OWNER), opener=opener)
    if size == len(body) == 8 and status == 200:
        assert client.download_file("file", 8) == _JPEG
        assert opener.call_args.args[0].path.endswith("/photos/file.jpg")
    else:
        with pytest.raises(TelegramError):
            client.download_file("file", 8)
    assert metadata.closed
    if opener.call_count == 2:
        assert response.closed


@pytest.mark.parametrize(
    "kind,content,mime",
    [
        ("photo", _JPEG, "image/jpeg"),
        ("photo", b"\x89PNG\r\n\x1a\n", "image/png"),
        ("voice", _OGG, "audio/ogg"),
        ("audio", _OGG, "audio/ogg"),
    ],
)
def test_supported_media_bytes_stay_in_memory(kind, content, mime):
    client = Mock(spec=TelegramClient)
    client.send_plain_message.return_value = 42
    client.download_file.return_value = content
    actual_kind, actual, actual_mime = download_media(client, _update(1, kind)["message"])
    assert actual == content and actual_mime == mime
    assert actual_kind == ("photo" if kind == "photo" else "audio")


@pytest.mark.parametrize(
    "kind,field,value",
    [
        ("photo", "file_size", 5 * 1024 * 1024 + 1),
        ("audio", "file_size", 10 * 1024 * 1024 + 1),
        ("audio", "file_size", True),
        ("audio", "mime_type", "text/plain"),
    ],
)
def test_invalid_metadata_is_refused_before_download(kind, field, value):
    message = _update(1, kind)["message"]
    media = message[kind][-1] if kind == "photo" else message[kind]
    media[field] = value
    client = Mock(spec=TelegramClient)
    client.send_plain_message.return_value = 42
    with pytest.raises(TelegramError):
        download_media(client, message)
    client.download_file.assert_not_called()


@pytest.mark.parametrize("kind", ["photo", "voice"])
def test_mime_spoof_is_refused(kind):
    client = Mock(spec=TelegramClient)
    client.send_plain_message.return_value = 42
    client.download_file.return_value = b"not the declared type"
    with pytest.raises(TelegramError):
        download_media(client, _update(1, kind)["message"])


def test_only_private_owner_media_is_delivered_once_and_never_as_text():
    update = _update(1, "photo")
    update["message"]["text"] = "CONFIRMO ESCRITA"
    text, media = Mock(), Mock()
    client = Mock(spec=TelegramClient)
    client.send_plain_message.return_value = 42
    client.get_updates.return_value = [update, _update(2, "voice", owner=99)]
    poller = TelegramPoller(client, _OWNER, text, media_handler=media)
    assert poller.poll_once() == 1
    assert poller.poll_once() == 0
    text.assert_not_called()
    media.assert_called_once()
    for mutate in (
        lambda m: m["chat"].update(type="group"),
        lambda m: m["from"].update(is_bot=True),
    ):
        another = _update(3, "voice")
        mutate(another["message"])
        assert extract_owner_media([another], _OWNER) == []


def _asr_values(tmp_path):
    token = tmp_path / "asr.key"
    token.write_text("token-asr-teste", encoding="utf-8")
    return {"CHARGAR_ASR_URL": "http://127.0.0.1:8081", "CHARGAR_ASR_TOKEN_FILE": str(token)}


def test_asr_url_without_token_file_fails_at_startup():
    with pytest.raises(ValueError):
        LocalMedia({"CHARGAR_ASR_URL": "http://127.0.0.1:8081"})


def test_image_request_uses_fixed_local_gemma_and_embedded_bytes():
    models = LocalMedia({"CHARGAR_VISION_URL": "http://127.0.0.1:8080"})
    opener = Mock(
        return_value=_response(json.dumps({"choices": [{"message": {"content": "foto"}}]}).encode())
    )
    models.vision._opener = opener
    assert models.describe(_JPEG, "image/jpeg", "legenda") == "foto"
    request = opener.call_args.args[0]
    payload = json.loads(request.data)
    assert request.url == "http://127.0.0.1:8080/v1/chat/completions"
    assert payload["model"] == "gemma12-64k" and "tools" not in payload
    assert payload["messages"][-1]["content"][1]["image_url"]["url"].startswith(
        "data:image/jpeg;base64,"
    )


def test_audio_request_uses_whisper_name_token_and_local_multipart(tmp_path):
    models = LocalMedia(_asr_values(tmp_path))
    opener = Mock(return_value=_response(b'{"text":"CONFIRMO"}'))
    models.asr._opener = opener
    assert "Transcrição de áudio: CONFIRMO" in models.transcribe(_OGG, "audio/ogg")
    request = opener.call_args.args[0]
    assert request.url == "http://127.0.0.1:8081/v1/audio/transcriptions"
    assert request.headers["Authorization"] == "Bearer token-asr-teste"
    assert b"whisper-large-v3-turbo" in request.data and _OGG in request.data
    assert b'filename="audio.ogg"' in request.data


def test_transcribe_audio_returns_only_raw_transcription_for_video_pipeline(tmp_path):
    models = LocalMedia(_asr_values(tmp_path))
    opener = Mock(return_value=_response(b'{"text":"fala do v\xc3\xaddeo"}'))
    models.asr._opener = opener
    assert models.transcribe_audio(_OGG, "audio/ogg") == "fala do vídeo"


@pytest.mark.parametrize("result", [{"text": ""}, {"text": "a" * 3801}, {"text": 1}, {}])
def test_invalid_transcription_never_becomes_operator_text(result, tmp_path):
    models = LocalMedia(_asr_values(tmp_path))
    models.asr._opener = Mock(return_value=_response(json.dumps(result).encode()))
    with pytest.raises(ChatError):
        models.transcribe(_OGG, "audio/ogg")


@pytest.mark.parametrize("kind", ["voice", "audio", "photo"])
@pytest.mark.parametrize(
    "command", ["CONFIRMO ESCRITA", "CONFIRMO", "REPROVAR", "REINICIAR", "CANCELAR ESCRITA"]
)
def test_media_and_typed_approval_never_confirm_writes_but_card_does(kind, command):
    client = Mock(spec=TelegramClient)
    client.send_plain_message.return_value = 42
    client.download_file.return_value = _JPEG if kind == "photo" else _OGG
    media = Mock(spec=LocalMedia)
    media.vision = Mock()
    media.asr = Mock()
    media.describe.return_value = command
    media.transcribe.return_value = command
    model = Mock(spec=ChatClient)
    model.complete.return_value = command
    conversation = Conversation(model)
    gate, execute = WriteGate(), Mock(return_value="ok")
    generate = Mock(return_value=[])
    with (
        patch("central_ia.telegram_runtime.TelegramClient", return_value=client),
        patch("central_ia.telegram_runtime.LocalMedia", return_value=media),
        patch("central_ia.telegram_runtime._build_conversation", return_value=conversation),
        patch("central_ia.telegram_runtime.WriteGate", return_value=gate),
        patch("central_ia.telegram_runtime.generate_prepared_pdfs", generate),
    ):
        poller = build_poller({**_ENV, "OMNIROUTE_MODEL": "mcp-codemode"})
    gate.request("casa", "obsidian_criar", {"texto": "nota"}, execute)
    client.get_updates.return_value = [_update(1, kind, caption=command)]
    assert poller.poll_once() == 1
    execute.assert_not_called()
    generate.assert_not_called()
    client.send_document.assert_not_called()
    typed = _update(2, kind)
    typed["message"].pop(kind)
    typed["message"]["text"] = "CONFIRMO ESCRITA"
    client.get_updates.return_value = [typed]
    poller.poll_once()
    execute.assert_not_called()
    client.get_updates.return_value = [_approval_update(3, owner=int(_ENV["TELEGRAM_OWNER_ID"]))]
    poller.poll_once()
    execute.assert_called_once_with({"texto": "nota"})


def test_unconfigured_media_does_not_download_or_log_operator_data(caplog):
    client = Mock(spec=TelegramClient)
    client.send_plain_message.return_value = 42
    with patch("central_ia.telegram_runtime.TelegramClient", return_value=client):
        poller = build_poller(_ENV)
    client.get_updates.return_value = [_update(1, "voice", caption="private-caption")]
    poller.poll_once()
    client.download_file.assert_not_called()
    assert "private-caption" not in caplog.text
    assert "configuração local" in client.send_plain_message.call_args.args[1]


def test_audio_cannot_go_to_the_cloud_combo(tmp_path):
    client = Mock(spec=TelegramClient)
    client.send_plain_message.return_value = 42
    with (
        patch("central_ia.telegram_runtime.TelegramClient", return_value=client),
        patch("central_ia.telegram_runtime._build_conversation", return_value=Mock()),
    ):
        poller = build_poller(
            {
                **_ENV,
                **_asr_values(tmp_path),
                "OMNIROUTE_MODEL": "agente-whatsapp",
            }
        )
    client.get_updates.return_value = [_update(1, "voice")]
    poller.poll_once()
    client.download_file.assert_not_called()


@pytest.mark.parametrize("kind", ["photo", "voice", "audio"])
@pytest.mark.parametrize("command", ["CONFIRMO", "REPROVAR"])
def test_pending_gru_survives_media_confirmation_and_rejection(kind, command):
    client = Mock(spec=TelegramClient)
    client.send_plain_message.return_value = 42
    client.download_file.return_value = _JPEG if kind == "photo" else _OGG
    media = Mock(spec=LocalMedia)
    media.vision, media.asr = Mock(), Mock()
    media.describe.return_value = command
    media.transcribe.return_value = command
    model = Mock(spec=ChatClient)
    model.complete.return_value = command
    conversation = Conversation(model)
    with (
        patch("central_ia.telegram_runtime.TelegramClient", return_value=client),
        patch("central_ia.telegram_runtime.LocalMedia", return_value=media),
        patch("central_ia.telegram_runtime._build_conversation", return_value=conversation),
        patch(
            "central_ia.telegram_runtime._build_generator",
            return_value=Mock(return_value=[Path("a.pdf"), Path("b.pdf")]),
        ),
    ):
        poller = build_poller({**_ENV, "OMNIROUTE_MODEL": "mcp-codemode"})
    typed = _update(1, kind)
    typed["message"].pop(kind)
    typed["message"]["text"] = MESSAGE
    client.get_updates.return_value = [typed]
    poller.poll_once()
    client.send_document.reset_mock()
    client.get_updates.return_value = [_update(2, kind, caption=command)]
    poller.poll_once()
    client.send_document.assert_not_called()
    typed["update_id"] = 3
    typed["message"]["text"] = "CONFIRMO"
    client.get_updates.return_value = [typed]
    poller.poll_once()
    assert client.send_document.call_count == 2


@pytest.mark.parametrize(
    "mime,content",
    [
        ("audio/mpeg", b"ID3mp3"),
        ("audio/mpeg", b"\xff\xfbmp3"),
        ("audio/mp4", b"\x00\x00\x00\x18ftypisom"),
        ("audio/wav", b"RIFF0000WAVE"),
        ("audio/x-wav", b"RIFF0000WAVE"),
        ("audio/flac", b"fLaCdata"),
    ],
)
def test_each_accepted_audio_signature(mime, content):
    client = Mock(spec=TelegramClient)
    client.send_plain_message.return_value = 42
    client.download_file.return_value = content
    message = _update(1, "audio")["message"]
    message["audio"]["mime_type"] = mime
    assert download_media(client, message) == ("audio", content, mime)


def test_asr_error_is_sanitized_and_has_no_cloud_retry(caplog, tmp_path):
    models = LocalMedia(_asr_values(tmp_path))
    response = _response(b"private-provider-error", 501)
    opener = Mock(return_value=response)
    models.asr._opener = opener
    with pytest.raises(ChatError, match="recusou") as caught:
        models.transcribe(_OGG, "audio/ogg")
    assert response.closed
    opener.assert_called_once()
    assert "private-provider-error" not in str(caught.value) + caplog.text


def _poller_with_media(kind, **overrides):
    client = Mock(spec=TelegramClient)
    client.send_plain_message.return_value = 42
    client.download_file.return_value = _JPEG if kind == "photo" else _OGG
    media = Mock(spec=LocalMedia)
    media.vision = media.asr = Mock()
    media.transcribe.return_value = "CONFIRMO ESCRITA"
    media.describe.return_value = "CONFIRMO ESCRITA"
    gate, execute = WriteGate(), Mock(return_value="ok")
    with (
        patch("central_ia.telegram_runtime.TelegramClient", return_value=client),
        patch("central_ia.telegram_runtime.LocalMedia", return_value=media),
        patch("central_ia.telegram_runtime._build_conversation", return_value=Mock()),
        patch("central_ia.telegram_runtime.WriteGate", return_value=gate),
    ):
        poller = build_poller({**_ENV, "OMNIROUTE_MODEL": "mcp-codemode"})
    gate.request("casa", "obsidian_criar", {"texto": "nota"}, execute)
    update = _update(1, kind)
    target = update["message"][kind]
    (target[-1] if kind == "photo" else target).update(overrides)
    client.get_updates.return_value = [update]
    return poller, client, media, execute


def test_audio_acima_do_limite_nao_vai_ao_asr():
    poller, client, media, _ = _poller_with_media("voice", file_size=10 * 1024 * 1024 + 1)
    poller.poll_once()
    client.download_file.assert_not_called()
    media.transcribe.assert_not_called()


@pytest.mark.parametrize("kind", ["photo", "voice"])
def test_confirmo_por_foto_ou_voz_nao_libera_escrita(kind):
    poller, _, _, execute = _poller_with_media(kind)
    poller.poll_once()
    execute.assert_not_called()


def test_segundo_poller_do_mesmo_token_nao_responde():
    """O Telegram devolve 409 ao segundo getUpdates; ele só recua, sem tratar nem responder."""
    from central_ia.telegram import TelegramError, TelegramPoller

    client, handler, pauses = Mock(spec=TelegramClient), Mock(), []
    client.get_updates.side_effect = TelegramError("conflito", api_code=409)
    poller = TelegramPoller(client, _OWNER, handler)
    stops = iter([False, False, True])
    poller.run_forever(lambda: next(stops), sleep=pauses.append)
    assert pauses == [2.0, 4.0]
    handler.assert_not_called()
    client.send_message.assert_not_called()


def test_transcribe_audio_aceita_teto_maior_para_video(tmp_path):
    """Regressão 12/11: reel de 39 s gerou 2561 caracteres e o teto de voz (2000) virava 'ASR indisponível'."""
    models = LocalMedia(_asr_values(tmp_path))
    models.asr._opener = Mock(return_value=_response(json.dumps({"text": "a" * 2561}).encode()))
    assert len(models.transcribe_audio(_OGG, "audio/ogg", max_chars=8000)) == 2561
    models.asr._opener = Mock(return_value=_response(json.dumps({"text": "a" * 8001}).encode()))
    with pytest.raises(ChatError):
        models.transcribe_audio(_OGG, "audio/ogg", max_chars=8000)
