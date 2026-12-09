"""Testes de regressão para o bug: contexto da foto perdido na mensagem seguinte.

Sintoma: foto → resposta do Gemma → mensagem de texto seguinte → modelo não sabe
do bicho, pois a descrição da foto nunca entrou no histórico da Conversation.

Cobertura:
1. Após processar uma foto, a descrição retorna ao histórico da Conversation.
2. O turno seguinte de texto vê a descrição no histórico enviado ao modelo.
3. Se a mensagem de texto for um reply, o texto citado é incluído no contexto.
"""

from __future__ import annotations

import tempfile
from pathlib import Path
from unittest.mock import Mock, patch

from central_ia.agent_chat import ChatClient, Conversation
from central_ia.telegram import TelegramClient, extract_owner_messages
from central_ia.telegram_media import LocalMedia
from central_ia.telegram_runtime import build_poller

_OWNER = 1234567
_JPEG = b"\xff\xd8\xffimage"
_ENV = {"TELEGRAM_BOT_TOKEN": "123456789:" + "A" * 35, "TELEGRAM_OWNER_ID": str(_OWNER)}


def _photo_update(number, caption="", owner=_OWNER):
    data = {"file_id": "test-file", "file_size": 8}
    return {
        "update_id": number,
        "message": {
            "message_id": number,
            "from": {"id": owner, "is_bot": False},
            "chat": {"id": owner, "type": "private"},
            "photo": [data],
            "caption": caption,
        },
    }


def _text_update(number, text, reply_to_text=None, owner=_OWNER):
    msg: dict = {
        "message_id": number,
        "from": {"id": owner, "is_bot": False},
        "chat": {"id": owner, "type": "private"},
        "text": text,
    }
    if reply_to_text is not None:
        msg["reply_to_message"] = {
            "message_id": number - 1,
            "from": {"id": owner},
            "chat": {"id": owner, "type": "private"},
            "text": reply_to_text,
        }
    return {"update_id": number, "message": msg}


# ---------------------------------------------------------------------------
# 1. Conversation.inject: insere no histórico sem chamar o modelo
# ---------------------------------------------------------------------------


def test_inject_adds_to_history_without_calling_model():
    """inject() entra no histórico; reply() subsequente vê o par injetado."""
    model = Mock(spec=ChatClient)
    model.complete.return_value = "Resposta do modelo"
    conv = Conversation(model)

    conv.inject("Que bicho é esse?", "Um pequeno falcão.")

    assert model.complete.call_count == 0
    assert len(conv._history) == 2  # noqa: SLF001
    assert conv._history[0] == {"role": "user", "content": "Que bicho é esse?"}  # noqa: SLF001
    assert conv._history[1] == {"role": "assistant", "content": "Um pequeno falcão."}  # noqa: SLF001


def test_inject_appears_in_next_reply_context():
    """O modelo recebe a descrição injetada quando o dono manda a próxima mensagem."""
    model = Mock(spec=ChatClient)
    model.complete.return_value = "Ligue para o IBAMA."
    conv = Conversation(model)

    conv.inject("Que bicho é esse?", "Um pequeno falcão.")
    conv.reply("Pra quem ligo?")

    sent_messages = model.complete.call_args.args[0]
    roles = [m["role"] for m in sent_messages]
    contents = [m["content"] for m in sent_messages]

    assert "system" in roles
    assert {"role": "user", "content": "Que bicho é esse?"} in sent_messages
    assert {"role": "assistant", "content": "Um pequeno falcão."} in sent_messages
    assert "Pra quem ligo?" in contents


def test_inject_respects_max_turns():
    """inject() conta como um turno para o limite de memória curta."""
    model = Mock(spec=ChatClient)
    model.complete.return_value = "ok"
    conv = Conversation(model, max_turns=1)

    conv.inject("foto pergunta", "foto resposta")
    conv.reply("próxima pergunta")  # deve deslocar o par injetado

    assert len(conv._history) == 2  # noqa: SLF001
    assert conv._history[0]["content"] == "próxima pergunta"  # noqa: SLF001


# ---------------------------------------------------------------------------
# 2. handle_media injeta a descrição na Conversation quando há conversa ativa
# ---------------------------------------------------------------------------


def _build_poller_with_mocks(env=None, *, vision_description="Um pequeno falcão."):
    """Monta poller com Telegram, LocalMedia e Conversation substituídos."""
    from central_ia.agent_chat import ChatClient as RealChatClient

    client = Mock(spec=TelegramClient)
    client.send_message.return_value = 1
    model = Mock(spec=RealChatClient)
    model.complete.return_value = "Ligue para o IBAMA."
    model.last_model = None

    media = Mock(spec=LocalMedia)
    media.vision = Mock()
    media.asr = None
    media.describe.return_value = vision_description

    key_file = Path(tempfile.mkdtemp()) / "bot.key"
    key_file.write_text("chave-sintetica-0123456789abcdef\n", encoding="utf-8")
    real_env = {
        **(env or _ENV),
        "OMNIROUTE_URL": "http://127.0.0.1:20128",
        "OMNIROUTE_KEY_FILE": str(key_file),
    }
    client.download_file.return_value = _JPEG

    with (
        patch("central_ia.telegram_runtime.TelegramClient", return_value=client),
        patch("central_ia.telegram_runtime.LocalMedia", return_value=media),
        patch("central_ia.telegram_runtime.ChatClient", return_value=model),
        patch("central_ia.telegram_runtime.generate_prepared_pdfs", return_value=[]),
    ):
        poller = build_poller(real_env)

    return poller, client, model, media


def test_photo_description_is_injected_into_conversation_history():
    """Após foto, a descrição aparece no histórico enviado ao modelo na mensagem seguinte."""
    poller, client, model, media = _build_poller_with_mocks()

    # Passo 1: operador envia foto
    client.get_updates.return_value = [_photo_update(1, caption="Que bicho é esse?")]
    poller.poll_once()

    # Descrição enviada ao Telegram
    media.describe.assert_called_once()
    sent_texts = [call.args[1] for call in client.send_message.call_args_list]
    assert any("falcão" in t for t in sent_texts), "Descrição deve ser enviada ao Telegram"

    # Passo 2: operador pergunta na mensagem seguinte
    model.complete.reset_mock()
    client.get_updates.return_value = [_text_update(2, "Pra quem ligo?")]
    poller.poll_once()

    # O modelo deve ter sido chamado com o histórico contendo a foto
    assert model.complete.call_count == 1, "Modelo deve ser chamado na mensagem seguinte"
    messages_sent = model.complete.call_args.args[0]
    contents = [m["content"] for m in messages_sent]
    assert any(
        "falcão" in str(c) for c in contents
    ), "A descrição da foto deve aparecer no contexto enviado ao modelo"


def test_photo_description_without_conversation_does_not_crash():
    """Sem OMNIROUTE_URL configurado, a foto ainda é descrita e enviada sem crash."""
    client = Mock(spec=TelegramClient)
    client.send_message.return_value = 1

    media = Mock(spec=LocalMedia)
    media.vision = Mock()
    media.asr = None
    media.describe.return_value = "Um gavião."
    client.download_file.return_value = _JPEG

    with (
        patch("central_ia.telegram_runtime.TelegramClient", return_value=client),
        patch("central_ia.telegram_runtime.LocalMedia", return_value=media),
        patch("central_ia.telegram_runtime.generate_prepared_pdfs", return_value=[]),
    ):
        poller = build_poller(_ENV)

    client.get_updates.return_value = [_photo_update(1)]
    poller.poll_once()

    media.describe.assert_called_once()
    sent_texts = [call.args[1] for call in client.send_message.call_args_list]
    assert any("gavião" in t for t in sent_texts)


# ---------------------------------------------------------------------------
# 3. reply_to_message: texto citado entra no contexto do modelo
# ---------------------------------------------------------------------------


def test_reply_to_message_text_is_included_in_context():
    """Mensagem de texto com reply_to_message inclui o texto citado no contexto."""
    updates = [_text_update(2, "O bicho, no caso", reply_to_text="Um pequeno falcão.")]
    messages = extract_owner_messages(updates, _OWNER)

    assert len(messages) == 1
    _update_id, _sender, text = messages[0]
    assert "O bicho, no caso" in text
    assert "Um pequeno falcão." in text


def test_reply_to_message_without_text_is_ignored():
    """reply_to_message sem campo 'text' não causa erro nem inclui dado vazio."""
    update = _text_update(2, "O bicho, no caso")
    update["message"]["reply_to_message"] = {
        "message_id": 1,
        "from": {"id": _OWNER},
        "chat": {"id": _OWNER, "type": "private"},
        # sem 'text': reply de foto, por exemplo
    }
    messages = extract_owner_messages([update], _OWNER)

    assert len(messages) == 1
    _update_id, _sender, text = messages[0]
    assert text == "O bicho, no caso"


def test_reply_to_message_too_long_is_truncated():
    """Texto citado muito longo é truncado antes de entrar no contexto."""
    long_text = "x" * 500
    updates = [_text_update(2, "O bicho?", reply_to_text=long_text)]
    messages = extract_owner_messages(updates, _OWNER)

    assert len(messages) == 1
    _update_id, _sender, text = messages[0]
    assert len(text) <= 2000  # limite de _MAX_USER_CHARS do Conversation.reply
    assert "O bicho?" in text


def test_reply_to_with_photo_or_media_context_no_crash():
    """reply_to_message apontando para mídia (sem 'text') não quebra a extração."""
    update = _text_update(2, "Pra quem ligo?")
    update["message"]["reply_to_message"] = {
        "message_id": 1,
        "from": {"id": _OWNER},
        "chat": {"id": _OWNER, "type": "private"},
        "photo": [{"file_id": "abc", "file_size": 100}],
        # sem 'text' — reply de uma foto enviada pelo dono
    }
    messages = extract_owner_messages([update], _OWNER)

    assert len(messages) == 1
    _update_id, _sender, text = messages[0]
    assert text == "Pra quem ligo?"


def test_full_scenario_photo_then_reply_to_bot_response():
    """Cenário completo: foto → resposta → reply do operador → modelo vê tudo."""
    poller, client, model, media = _build_poller_with_mocks(vision_description="Um pequeno falcão.")

    # Turno 1: foto
    client.get_updates.return_value = [_photo_update(1, caption="Que bicho é esse?")]
    poller.poll_once()

    # Turno 2: operador replica a resposta do bot e pergunta mais
    model.complete.reset_mock()
    client.get_updates.return_value = [
        _text_update(2, "Pra quem ligo? Achei ele aqui no quartel", reply_to_text=None)
    ]
    poller.poll_once()

    messages_sent = model.complete.call_args.args[0]
    contents = " ".join(str(m["content"]) for m in messages_sent)
    assert "falcão" in contents, "Descrição da foto deve estar no contexto"
    assert "Pra quem ligo?" in contents
