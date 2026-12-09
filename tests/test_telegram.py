"""Testes do contrato local do cliente Telegram em modo polling (sem rede)."""

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock

import pytest

_OWNER = 1234567
_FAKE_CREDENTIAL = "123456789:" + "A" * 35


def test_retry_resumes_failed_block_without_replaying_delivered_block(monkeypatch):
    from central_ia.telegram import TelegramError

    client, _ = _client()
    sent, delivered, pauses = [], [], []

    def post(method, payload):
        block = payload["text"]
        sent.append(block)
        if len(sent) == 2:
            raise TelegramError("rede antes do envio")
        delivered.append(block)
        return {"ok": True, "result": {"message_id": len(delivered)}}

    monkeypatch.setattr("central_ia.telegram._MAX_TEXT_CHARS", 10)
    monkeypatch.setattr("central_ia.telegram.time.sleep", pauses.append)
    monkeypatch.setattr(client, "_post_json", post)
    assert client.send_message(str(_OWNER), "a" * 10 + "b" * 10) == 2
    assert delivered == ["a" * 10, "b" * 10]
    assert sent == ["a" * 10, "b" * 10, "b" * 10]
    assert pauses == [0.25]


@pytest.mark.parametrize("code", [400, 401, 403, 404])
def test_definitive_api_refusal_is_never_retried(monkeypatch, code):
    from central_ia.telegram import TelegramError

    client, seen = _client({"ok": False, "error_code": code})
    pauses = []
    monkeypatch.setattr("central_ia.telegram.time.sleep", pauses.append)
    with pytest.raises(TelegramError):
        client.send_plain_message(str(_OWNER), "resposta")
    assert len(seen) == 1 and pauses == []


@pytest.mark.parametrize(
    "response", [b"broken", {"ok": True}, {"ok": True, "result": {}}, {"result": {"message_id": 9}}]
)
def test_unconfirmed_response_is_never_retried(monkeypatch, response):
    from central_ia.telegram import TelegramError

    client, seen = _client(response)
    pauses = []
    monkeypatch.setattr("central_ia.telegram.time.sleep", pauses.append)
    with pytest.raises(TelegramError) as error:
        client.send_message(str(_OWNER), "resposta")
    assert error.value.delivery_unknown
    assert len(seen) == 1 and pauses == []


def test_connect_failure_retries_before_post_but_lost_ack_does_not(monkeypatch):
    from central_ia.telegram import TelegramClient, TelegramConfig, TelegramError

    connection = Mock()
    connection.connect.side_effect = [OSError("connect"), OSError("connect"), None]
    connection.getresponse.return_value = _Response({"ok": True, "result": {"message_id": 9}})
    monkeypatch.setattr(
        "central_ia.telegram.http.client.HTTPSConnection", lambda *args, **kwargs: connection
    )
    pauses = []
    monkeypatch.setattr("central_ia.telegram.time.sleep", pauses.append)
    client = TelegramClient(TelegramConfig(_FAKE_CREDENTIAL, _OWNER))
    assert client.send_message(str(_OWNER), "resposta") == 9
    assert connection.connect.call_count == 3
    connection.request.assert_called_once()
    assert pauses == [0.25, 0.5]

    connection.reset_mock()
    connection.connect.side_effect = None
    connection.getresponse.side_effect = OSError("ack perdido")
    pauses.clear()
    with pytest.raises(TelegramError) as error:
        client.send_message(str(_OWNER), "resposta")
    assert error.value.delivery_unknown
    connection.request.assert_called_once()
    assert pauses == []


@pytest.mark.parametrize("phase", ["request", "read"])
def test_network_failure_after_connect_is_not_retried(monkeypatch, phase):
    from central_ia.telegram import TelegramClient, TelegramConfig, TelegramError

    connection = Mock()
    if phase == "request":
        connection.request.side_effect = OSError("write interrompido")
    else:
        connection.getresponse.return_value.read.side_effect = OSError("resposta perdida")
    monkeypatch.setattr(
        "central_ia.telegram.http.client.HTTPSConnection", lambda *args, **kwargs: connection
    )
    sleep = Mock()
    monkeypatch.setattr("central_ia.telegram.time.sleep", sleep)
    client = TelegramClient(TelegramConfig(_FAKE_CREDENTIAL, _OWNER))
    with pytest.raises(TelegramError) as error:
        client.send_message(str(_OWNER), "resposta")
    assert error.value.delivery_unknown
    connection.request.assert_called_once()
    sleep.assert_not_called()


def test_transient_api_refusal_retries_but_unexpected_errors_do_not(monkeypatch):
    pauses = []
    monkeypatch.setattr("central_ia.telegram.time.sleep", pauses.append)
    client, seen = _client(
        {"ok": False, "error_code": 503}, {"ok": True, "result": {"message_id": 7}}
    )
    assert client.send_plain_message(str(_OWNER), "resposta") == 7
    assert len(seen) == 2 and pauses == [0.25]
    broken = Mock(side_effect=ValueError("bug"))
    monkeypatch.setattr(client, "_post_json", broken)
    with pytest.raises(ValueError):
        client.send_message(str(_OWNER), "resposta")
    broken.assert_called_once()


class _Response:
    """Resposta HTTP mínima para o dublê de rede."""

    def __init__(self, payload):
        self._raw = payload if isinstance(payload, bytes) else json.dumps(payload).encode("utf-8")

    def read(self, size=-1):
        return self._raw if size < 0 else self._raw[:size]

    def close(self):
        return None


def _client(*responses, error=None):
    """Cria um cliente cujo transporte devolve as respostas dadas, em ordem."""
    from central_ia.telegram import TelegramClient, TelegramConfig

    seen = []
    queue = list(responses)

    def opener(request, timeout):
        seen.append((request, timeout))
        if error is not None:
            raise error
        return _Response(queue.pop(0))

    return TelegramClient(TelegramConfig(_FAKE_CREDENTIAL, _OWNER), opener=opener), seen


def _update(update_id, text="GRU", user=_OWNER, chat=_OWNER, chat_type="private", is_bot=False):
    return {
        "update_id": update_id,
        "message": {
            "message_id": update_id,
            "from": {"id": user, "is_bot": is_bot},
            "chat": {"id": chat, "type": chat_type},
            "text": text,
        },
    }


class TelegramConfigTests(unittest.TestCase):
    """Valida a configuração sem vazar o token."""

    def test_chat_action_sends_typing_and_rejects_invalid_chat(self):
        from central_ia.telegram import TelegramError

        client, seen = _client({"ok": True, "result": True})
        client.send_chat_action(str(_OWNER))
        request = seen[0][0]
        self.assertTrue(request.path.endswith("/sendChatAction"))
        self.assertEqual(json.loads(request.data), {"chat_id": _OWNER, "action": "typing"})
        with self.assertRaises(TelegramError):
            client.send_chat_action("invalid")
        self.assertEqual(len(seen), 1)

    def test_loads_valid_environment_without_exposing_credential(self):
        from central_ia.telegram import TelegramConfig

        config = TelegramConfig.from_environment(
            {"TELEGRAM_BOT_TOKEN": _FAKE_CREDENTIAL, "TELEGRAM_OWNER_ID": str(_OWNER)}
        )

        self.assertEqual(config.owner_id, _OWNER)
        self.assertNotIn(_FAKE_CREDENTIAL, repr(config))

    def test_rejects_missing_values(self):
        from central_ia.telegram import TelegramConfig, TelegramError

        with self.assertRaises(TelegramError):
            TelegramConfig.from_environment({})

    def test_rejects_invalid_token_without_echoing_it(self):
        from central_ia.telegram import TelegramConfig, TelegramError

        env = {"TELEGRAM_BOT_TOKEN": "SEGREDO-INVALIDO", "TELEGRAM_OWNER_ID": str(_OWNER)}
        with self.assertRaises(TelegramError) as caught:
            TelegramConfig.from_environment(env)

        self.assertNotIn("SEGREDO-INVALIDO", str(caught.exception))

    def test_rejects_invalid_owner_id(self):
        from central_ia.telegram import TelegramConfig, TelegramError

        for owner in ("0", "abc", "-5", "1" * 20):
            with self.subTest(owner=owner):
                env = {"TELEGRAM_BOT_TOKEN": _FAKE_CREDENTIAL, "TELEGRAM_OWNER_ID": owner}
                with self.assertRaises(TelegramError):
                    TelegramConfig.from_environment(env)


class TelegramClientTests(unittest.TestCase):
    """Verifica requisições e tratamento de respostas da Bot API."""

    def test_get_updates_sends_offset_and_returns_list(self):
        client, seen = _client({"ok": True, "result": [_update(10)]})

        updates = client.get_updates(offset=42, poll_timeout=30)

        request, timeout = seen[0]
        self.assertEqual(request.path, f"/bot{_FAKE_CREDENTIAL}/getUpdates")
        body = json.loads(request.data)
        self.assertEqual(body["offset"], 42)
        self.assertEqual(body["timeout"], 30)
        self.assertEqual(body["allowed_updates"], ["message", "message_reaction", "callback_query"])
        self.assertEqual(timeout, 15.0 + 30)
        self.assertEqual(updates[0]["update_id"], 10)
        self.assertNotIn(_FAKE_CREDENTIAL, repr(request))

    def test_get_updates_without_offset_omits_field(self):
        client, seen = _client({"ok": True, "result": []})

        client.get_updates()

        self.assertNotIn("offset", json.loads(seen[0][0].data))

    def test_get_updates_rejects_invalid_arguments(self):
        from central_ia.telegram import TelegramError

        client, _ = _client()
        for kwargs in ({"poll_timeout": 51}, {"poll_timeout": -1}, {"poll_timeout": True}):
            with self.subTest(kwargs=kwargs), self.assertRaises(TelegramError):
                client.get_updates(**kwargs)
        with self.assertRaises(TelegramError):
            client.get_updates(offset=-1)

    def test_api_error_keeps_only_numeric_code(self):
        from central_ia.telegram import TelegramError

        client, _ = _client({"ok": False, "error_code": 409, "description": "segredo-externo"})

        with self.assertRaises(TelegramError) as caught:
            client.get_updates()

        self.assertEqual(caught.exception.api_code, 409)
        self.assertNotIn("segredo-externo", str(caught.exception))

    def test_rejects_malformed_and_oversized_responses(self):
        from central_ia.telegram import TelegramError

        for response in ({"ok": True, "result": {}}, [1, 2], b"nao-json", b"x" * 1_048_577):
            with self.subTest(response=str(response)[:20]):
                client, _ = _client(response)
                with self.assertRaises(TelegramError):
                    client.get_updates()

    def test_transport_failure_does_not_leak_credential(self):
        from central_ia.telegram import TelegramError

        client, _ = _client(error=OSError(f"falha em /bot{_FAKE_CREDENTIAL}/getUpdates"))

        with self.assertRaises(TelegramError) as caught:
            client.get_updates()

        self.assertNotIn(_FAKE_CREDENTIAL, str(caught.exception))
        self.assertIsNone(caught.exception.__cause__)
        self.assertTrue(caught.exception.__suppress_context__)

    def test_send_message_posts_private_chat_payload(self):
        client, seen = _client({"ok": True, "result": {"message_id": 9}})

        message_id = client.send_message(str(_OWNER), "Olá")

        self.assertEqual(message_id, 9)
        request = seen[0][0]
        self.assertTrue(request.path.endswith("/sendMessage"))
        body = json.loads(request.data)
        self.assertEqual(body["chat_id"], _OWNER)
        self.assertEqual(body["text"], "Olá")
        self.assertEqual(body["parse_mode"], "HTML")
        self.assertTrue(body["link_preview_options"]["is_disabled"])

    def test_send_message_splits_and_returns_last_id(self):
        client, seen = _client(
            *({"ok": True, "result": {"message_id": index}} for index in (9, 10, 11))
        )

        self.assertEqual(client.send_message(str(_OWNER), "a" * 9000), 11)

        self.assertEqual(len(seen), 3)
        bodies = [json.loads(request.data) for request, _ in seen]
        self.assertEqual([len(body["text"]) for body in bodies], [4096, 4096, 808])
        self.assertEqual("".join(body["text"] for body in bodies), "a" * 9000)
        for (request, _), body in zip(seen, bodies, strict=True):
            self.assertTrue(request.path.endswith("/sendMessage"))
            self.assertEqual(body["parse_mode"], "HTML")
            self.assertEqual(body["chat_id"], _OWNER)
            self.assertTrue(body["link_preview_options"]["is_disabled"])

    def test_send_message_formats_and_escapes(self):
        client, seen = _client({"ok": True, "result": {"message_id": 9}})
        client.send_message(str(_OWNER), "**oi** <script> &")
        self.assertEqual(json.loads(seen[0][0].data)["text"], "<b>oi</b> &lt;script&gt; &amp;")

    def test_send_plain_message_preserves_confirmation_and_splits(self):
        from tests.test_telegram_format import _visible

        client, seen = _client(
            *({"ok": True, "result": {"message_id": index}} for index in range(1, 5))
        )
        text = "**literal** _rascunho_.md <x> & `c`\n" * 200
        last_id = client.send_plain_message(str(_OWNER), text)
        self.assertEqual(last_id, len(seen))
        bodies = [json.loads(request.data) for request, _ in seen]
        self.assertGreater(len(bodies), 1)
        self.assertEqual("".join(_visible(body["text"]) for body in bodies), text)
        self.assertTrue(all(len(body["text"]) <= 4096 for body in bodies))
        self.assertTrue(all(body["parse_mode"] == "HTML" for body in bodies))

    def test_set_reaction_envia_emoji(self):
        client, seen = _client({"ok": True, "result": True})

        self.assertIsNone(client.set_reaction(str(_OWNER), 7))

        request = seen[0][0]
        self.assertTrue(request.path.endswith("/setMessageReaction"))
        body = json.loads(request.data)
        self.assertEqual(body["chat_id"], _OWNER)
        self.assertEqual(body["message_id"], 7)
        self.assertEqual(body["reaction"], [{"type": "emoji", "emoji": "👀"}])

    def test_set_reaction_rejects_invalid_input(self):
        from central_ia.telegram import TelegramError

        client, _ = _client()
        for chat, message_id in (("abc", 1), (str(_OWNER), -1), (str(_OWNER), True)):
            with self.assertRaises(TelegramError):
                client.set_reaction(chat, message_id)

    def test_send_message_rejects_invalid_input(self):
        from central_ia.telegram import TelegramError

        client, seen = _client()
        for chat_id, text in (
            ("+5511999999999", "oi"),
            ("abc", "oi"),
            ("0", "oi"),
            (str(_OWNER), "   "),
        ):
            with self.subTest(chat_id=chat_id, size=len(text)), self.assertRaises(TelegramError):
                client.send_message(chat_id, text)
        self.assertEqual(seen, [])

    def test_send_document_builds_multipart(self):
        client, seen = _client({"ok": True, "result": {"message_id": 11}})
        with TemporaryDirectory() as directory:
            pdf = Path(directory) / "gru.pdf"
            pdf.write_bytes(b"%PDF-1.4 conteudo")

            message_id = client.send_document(str(_OWNER), pdf, caption="Lote 1")

        self.assertEqual(message_id, 11)
        self.assertGreaterEqual(seen[0][1], 60.0)
        request = seen[0][0]
        self.assertTrue(request.path.endswith("/sendDocument"))
        self.assertIn("multipart/form-data; boundary=", request.get_header("Content-Type"))
        self.assertIn(b'name="chat_id"', request.data)
        self.assertIn(str(_OWNER).encode(), request.data)
        self.assertIn(b'name="caption"', request.data)
        self.assertIn(b'filename="gru.pdf"', request.data)
        self.assertIn(b"%PDF-1.4 conteudo", request.data)

    def test_send_document_rejects_invalid_files(self):
        from central_ia.telegram import TelegramError

        client, seen = _client()
        with TemporaryDirectory() as directory:
            empty = Path(directory) / "vazio.pdf"
            empty.write_bytes(b"")
            good = Path(directory) / "ok.pdf"
            good.write_bytes(b"%PDF")
            cases = (
                (Path(directory) / "inexistente.pdf", None, None),
                (empty, None, None),
                (good, "../fuga.pdf", None),
                (good, None, "c" * 1025),
            )
            for path, filename, caption in cases:
                with (
                    self.subTest(path=path.name, filename=filename),
                    self.assertRaises(TelegramError),
                ):
                    client.send_document(str(_OWNER), path, filename=filename, caption=caption)
        self.assertEqual(seen, [])


class ExtractOwnerMessagesTests(unittest.TestCase):
    """Garante que só o texto do dono, em chat privado, passa pelo filtro."""

    def test_accepts_owner_private_text(self):
        from central_ia.telegram import extract_owner_messages

        self.assertEqual(
            extract_owner_messages([_update(5, "GRU")], _OWNER), [(5, str(_OWNER), "GRU")]
        )

    def test_reply_quote_gives_room_to_owner_text_and_stays_within_limit(self):
        from central_ia.telegram import extract_owner_messages

        update = _update(7, "salve no Notion")
        update["message"]["reply_to_message"] = {"text": "resumo " * 800}
        [(_, _, text)] = extract_owner_messages([update], _OWNER)

        self.assertLessEqual(len(text), 4096)
        self.assertTrue(text.startswith("[Em resposta a: «resumo "))
        self.assertTrue(text.endswith("»]\nsalve no Notion"))
        self.assertGreater(len(text), 4000)

    def test_reply_quote_dropped_when_owner_text_leaves_no_room(self):
        from central_ia.telegram import extract_owner_messages

        update = _update(7, "x" * 4050)
        update["message"]["reply_to_message"] = {"text": "citação"}

        self.assertEqual(extract_owner_messages([update], _OWNER), [(7, str(_OWNER), "x" * 4050)])

    def test_ignores_everything_else(self):
        from central_ia.telegram import extract_owner_messages

        not_text = _update(8)
        not_text["message"].pop("text")
        not_text["message"]["voice"] = {"file_id": "x"}
        updates = [
            _update(1, user=999),
            _update(2, chat=999),
            _update(3, chat_type="group"),
            _update(4, is_bot=True),
            _update(5, text="   "),
            _update(6, text="a" * 4097),
            _update(True),
            _update(-1),
            not_text,
            {"update_id": 9, "edited_message": {"text": "x"}},
            "lixo",
        ]

        self.assertEqual(extract_owner_messages(updates, _OWNER), [])
        self.assertEqual(extract_owner_messages({"nao": "lista"}, _OWNER), [])


class _FakeClient:
    """Dublê do cliente que registra os offsets pedidos."""

    def __init__(self, batches):
        self._batches = list(batches)
        self.offsets = []
        self.reactions = []
        self.reaction_error = None

    def set_reaction(self, chat_id, message_id, emoji="👀"):
        self.reactions.append((chat_id, message_id))
        if self.reaction_error is not None:
            raise self.reaction_error

    def get_updates(self, offset=None, poll_timeout=30):
        self.offsets.append(offset)
        batch = self._batches.pop(0)
        if isinstance(batch, Exception):
            raise batch
        return batch


class TelegramPollerTests(unittest.TestCase):
    """Verifica offset, entrega ao tratador e recuo após falhas."""

    def test_delivers_only_owner_messages_and_advances_offset(self):
        from central_ia.telegram import TelegramPoller

        client = _FakeClient([[_update(10, "GRU"), _update(11, "oi", user=999)], []])
        received = []
        poller = TelegramPoller(
            client, _OWNER, lambda sender, text: received.append((sender, text))
        )

        self.assertEqual(poller.poll_once(), 1)
        poller.poll_once()

        self.assertEqual(received, [(str(_OWNER), "GRU")])
        self.assertEqual(client.offsets, [None, 12])

    def test_reacts_to_owner_text_and_media_but_not_to_strangers(self):
        from central_ia.telegram import TelegramPoller

        voice = _update(31, "")
        voice["message"].pop("text")
        voice["message"]["voice"] = {"file_id": "x"}
        client = _FakeClient([[_update(30, "oi"), voice, _update(32, "oi", user=999)]])
        poller = TelegramPoller(
            client, _OWNER, lambda sender, text: None, media_handler=lambda sender, message: None
        )

        poller.poll_once()

        self.assertEqual(client.reactions, [(str(_OWNER), 30), (str(_OWNER), 31)])

    def test_falha_da_reacao_nao_derruba_a_conversa(self):
        from central_ia.telegram import TelegramError, TelegramPoller

        client = _FakeClient([[_update(40, "oi")]])
        client.reaction_error = TelegramError("A API do Telegram recusou a operação", api_code=400)
        received = []
        poller = TelegramPoller(client, _OWNER, lambda sender, text: received.append(text))

        with self.assertLogs("central_ia.telegram", level="WARNING") as logs:
            self.assertEqual(poller.poll_once(), 1)

        self.assertEqual(received, ["oi"])
        self.assertIn("TelegramError", "".join(logs.output))
        self.assertNotIn("recusou", "".join(logs.output))

    def test_reacao_nao_confirma_escrita(self):
        from central_ia.telegram import extract_owner_messages
        from central_ia.write_gate import WriteGate

        gate = WriteGate()
        gate.bind(lambda text: 12)
        gate.request("casa", "x_criar", {}, lambda frozen: "feito")
        reaction_update = {
            "update_id": 50,
            "message_reaction": {
                "chat": {"id": _OWNER, "type": "private"},
                "new_reaction": [{"type": "emoji", "emoji": "👍"}],
            },
        }

        self.assertEqual(extract_owner_messages([reaction_update], _OWNER), [])
        self.assertIsNone(gate.handle_reply("👍"))
        self.assertIn("Gravado", gate.handle_decision(12, True))  # o pedido continua pendente

    def test_offset_advances_before_handler_so_failures_are_not_redelivered(self):
        from central_ia.telegram import TelegramPoller

        client = _FakeClient([[_update(20, "GRU")], []])
        calls = []

        def handler(sender, text):
            calls.append(text)
            raise RuntimeError("segredo-do-tratador")

        poller = TelegramPoller(client, _OWNER, handler)

        with self.assertLogs("central_ia.telegram", level="ERROR") as logs:
            poller.poll_once()
        poller.poll_once()

        self.assertEqual(calls, ["GRU"])
        self.assertEqual(client.offsets, [None, 21])
        self.assertIn("RuntimeError", "".join(logs.output))
        self.assertNotIn("segredo-do-tratador", "".join(logs.output))

    def test_handler_telegram_error_logs_sanitized_message_and_code(self):
        from central_ia.telegram import TelegramError, TelegramPoller

        def handler(sender, text):
            raise TelegramError("PDF inexistente", api_code=400)

        poller = TelegramPoller(_FakeClient([[_update(40, "GRU")]]), _OWNER, handler)

        with self.assertLogs("central_ia.telegram", level="ERROR") as logs:
            poller.poll_once()

        self.assertIn("PDF inexistente (código 400)", "".join(logs.output))

    def test_ignores_updates_below_current_offset(self):
        from central_ia.telegram import TelegramPoller

        client = _FakeClient([[_update(30, "GRU")], [_update(29, "velho"), _update(31, "novo")]])
        received = []
        poller = TelegramPoller(client, _OWNER, lambda sender, text: received.append(text))

        poller.poll_once()
        poller.poll_once()

        self.assertEqual(received, ["GRU", "novo"])

    def test_run_forever_backs_off_after_api_errors_and_stops(self):
        from central_ia.telegram import TelegramError, TelegramPoller

        client = _FakeClient(
            [TelegramError("x", api_code=409), TelegramError("x", api_code=409), [], []]
        )
        poller = TelegramPoller(client, _OWNER, lambda sender, text: None)
        sleeps = []
        stops = iter([False, False, False, False, True])

        with self.assertLogs("central_ia.telegram", level="WARNING"):
            poller.run_forever(lambda: next(stops), sleep=sleeps.append)

        self.assertEqual(sleeps, [2.0, 4.0])
        self.assertEqual(len(client.offsets), 4)


class SendPhotoTests(unittest.TestCase):
    def test_send_photo_multipart_e_limite_5mib(self):
        from central_ia.telegram import TelegramError

        client, seen = _client({"ok": True, "result": {"message_id": 21}})
        self.assertEqual(client.send_photo(str(_OWNER), "gato.png", b"PNG dados"), 21)
        request = seen[0][0]
        self.assertTrue(request.path.endswith("/sendPhoto"))
        self.assertIn("multipart/form-data; boundary=", request.get_header("Content-Type"))
        self.assertIn(b'name="chat_id"', request.data)
        self.assertIn(b'name="photo"; filename="gato.png"', request.data)
        self.assertIn(b"Content-Type: image/png", request.data)
        self.assertIn(b"PNG dados", request.data)

        client, seen = _client()
        for name, data in (
            ("gato.png", b"x" * (5 * 1024 * 1024 + 1)),
            ("gato.png", b""),
            ("gato.gif", b"x"),
            ("../gato.png", b"x"),
        ):
            with self.subTest(name=name, size=len(data)), self.assertRaises(TelegramError):
                client.send_photo(str(_OWNER), name, data)
        with self.assertRaises(TelegramError):
            client.send_photo("abc", "gato.png", b"x")
        self.assertEqual(seen, [])

        for name, mime in (
            ("g.webp", b"image/webp"),
            ("g.JPG", b"image/jpeg"),
            ("g.png", b"image/png"),
        ):
            client, seen = _client({"ok": True, "result": {"message_id": 23}})
            client.send_photo(str(_OWNER), name, b"x")
            self.assertIn(b"Content-Type: " + mime + b"\r\n", seen[0][0].data, name)

        client, _ = _client({"ok": True, "result": {"message_id": 22}})
        self.assertEqual(client.send_photo(str(_OWNER), "g.webp", b"x" * (5 * 1024 * 1024)), 22)


if __name__ == "__main__":
    unittest.main()


def _decision_poller(update):
    from central_ia.telegram import TelegramPoller

    client = _FakeClient([[update]])
    client.sent, client.cleared, client.answered = [], [], []
    client.send_plain_message = lambda chat, text: client.sent.append(text)
    client.clear_buttons = lambda chat, message_id: client.cleared.append(message_id)
    client.answer_callback = lambda callback_id, text="": client.answered.append(callback_id)
    calls = []

    def decide(message_id, confirm):
        calls.append((message_id, confirm))
        return "ok"

    poller = TelegramPoller(client, _OWNER, lambda s, t: None, decision_handler=decide)
    return poller, client, calls


def _reaction(emojis, user=_OWNER):
    return {
        "update_id": 70,
        "message_reaction": {
            "message_id": 9,
            "user": {"id": user, "is_bot": False},
            "chat": {"id": _OWNER, "type": "private"},
            "new_reaction": [{"type": "emoji", "emoji": e} for e in emojis],
        },
    }


def _tap(data="wg:ok", user=_OWNER):
    return {
        "update_id": 71,
        "callback_query": {
            "id": "abc123",
            "from": {"id": user, "is_bot": False},
            "data": data,
            "message": {"message_id": 9, "chat": {"id": _OWNER, "type": "private"}},
        },
    }


def test_reacao_polegar_decide_e_outros_emojis_ignoram():
    for emojis, expected in (
        (["👍"], [(9, True)]),
        (["👎"], [(9, False)]),
        (["🔥"], []),
        (["👍", "👎"], []),
    ):
        poller, client, calls = _decision_poller(_reaction(emojis))
        poller.poll_once()
        assert calls == expected
        assert client.cleared == ([9] if expected else [])
    poller, _, calls = _decision_poller(_reaction(["👍"], user=42))
    poller.poll_once()
    assert calls == []


def test_toque_no_botao_decide_so_para_o_dono_e_dado_conhecido():
    poller, client, calls = _decision_poller(_tap("wg:no"))
    poller.poll_once()
    assert calls == [(9, False)] and client.answered == ["abc123"] and client.cleared == [9]
    for update in (_tap(user=42), _tap("outro")):
        poller, _, calls = _decision_poller(update)
        poller.poll_once()
        assert calls == []


def test_decide_is_public_returns_result_and_none_when_it_does_not_apply():
    from central_ia.telegram import TelegramPoller

    client = Mock()
    continued = []
    results = {9: "Gravado: ok"}
    poller = TelegramPoller(
        client,
        _OWNER,
        lambda s, t: None,
        decision_handler=lambda message_id, confirm: results.get(message_id),
        after_decision=lambda: continued.append(True),
    )

    assert poller.decide(9, True) == "Gravado: ok"
    client.send_plain_message.assert_called_once_with(str(_OWNER), "Gravado: ok")
    client.clear_buttons.assert_called_once_with(str(_OWNER), 9)
    assert continued == [True]
    assert poller.decide(8, True) is None
    assert client.send_plain_message.call_count == 1
    assert TelegramPoller(client, _OWNER, lambda s, t: None).decide(9, True) is None
