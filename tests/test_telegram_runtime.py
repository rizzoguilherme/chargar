"""Testes da montagem do runtime Telegram, com navegador e rede substituídos."""

import unittest
import json
import pytest
from pathlib import Path
from tests.test_write_gate import _approval_update

from unittest.mock import Mock, patch

from tests.test_gru_message import MESSAGE
from tests.test_telegram import _client
from tests.test_telegram_format import _visible

_OWNER = 1234567
_ENV = {
    "TELEGRAM_BOT_TOKEN": "123456789:" + "A" * 35,
    "TELEGRAM_OWNER_ID": str(_OWNER),
    "CHARGAR_DEBOUNCE_S": "0",  # lote de texto desligado; os testes do lote ligam a janela
}


@pytest.mark.parametrize("command", ["pergunta", "/claude pergunta"])
@pytest.mark.parametrize("failures", [2, 3])
def test_final_send_retries_without_repeating_model_or_bridge(
    monkeypatch, caplog, command, failures
):
    from central_ia.telegram import TelegramClient, TelegramConfig, TelegramError
    from central_ia.telegram_runtime import build_poller
    from central_ia.agent_tools import AgentTools
    from tests.test_telegram import _Response

    delivered, attempts, pauses, spoken = [], [], [], []
    updates = [_update(1, command)]
    bridge = _Ponte("resposta")
    model = Mock()
    model.reply.return_value = "resposta"
    model.last_stats = {"rounds": 1, "discovery_s": 0, "model_s": 0, "tools_s": 0}

    def open_request(request, timeout):
        if request.path.endswith("/getUpdates"):
            return _Response({"ok": True, "result": updates})
        if request.path.endswith("/sendMessage"):
            text = json.loads(request.data)["text"]
            attempts.append(text)
            if len(attempts) <= failures:
                raise TelegramError("falha sintética antes de enviar")
            delivered.append(text)
            return _Response({"ok": True, "result": {"message_id": 42}})
        return _Response({"ok": True, "result": True})

    client = TelegramClient(TelegramConfig.from_environment(_ENV), opener=open_request)
    monkeypatch.setattr("central_ia.telegram_runtime.TelegramClient", lambda config: client)
    monkeypatch.setattr("central_ia.telegram_runtime._build_conversation", lambda *args: model)
    monkeypatch.setattr(
        "central_ia.telegram_runtime._build_agent_bridge", lambda *args: AgentTools(bridge)
    )
    monkeypatch.setattr("central_ia.telegram.time.sleep", pauses.append)
    poller = build_poller(_ENV, on_speak=spoken.append)
    assert poller.poll_once() == 1
    assert attempts == ["resposta"] * 3
    assert pauses == [0.25, 0.5]
    assert delivered == (["resposta"] if failures == 2 else [])
    assert spoken == (["resposta"] if failures == 2 else [])
    if failures == 3:
        assert "falha ao responder na conversa" in caplog.text
    assert model.reply.call_count == (0 if command.startswith("/") else 1)
    assert len(bridge.requests) == (1 if command.startswith("/") else 0)
    if failures == 3:
        updates[:] = [_update(2, "/start")]
        assert poller.poll_once() == 1
        assert "Central IA" in delivered[-1]


def test_owner_reaction_is_silent_deduplicated_and_never_confirms_write(monkeypatch, caplog):
    from central_ia.telegram import TelegramClient
    from central_ia.telegram_runtime import build_poller
    from central_ia.write_gate import WriteGate

    client = Mock(spec=TelegramClient)
    client.send_plain_message.return_value = 42
    gate = WriteGate()
    execute = Mock()
    gate.bind(lambda text: None)
    gate.request("notion", "notion_criar_pagina", {}, execute)
    monkeypatch.setattr("central_ia.telegram_runtime.TelegramClient", lambda config: client)
    monkeypatch.setattr("central_ia.telegram_runtime.WriteGate", lambda: gate)
    poller = build_poller(_ENV)
    reaction = {
        "update_id": 4,
        "message_reaction": {
            "chat": {"id": _OWNER, "type": "private"},
            "user": {"id": _OWNER, "is_bot": False},
            "message_id": 9,
            "new_reaction": [{"type": "emoji", "emoji": "👍"}],
            "old_reaction": [],
        },
    }
    client.get_updates.return_value = [reaction]
    with caplog.at_level("INFO", logger="central_ia.telegram"):
        assert poller.poll_once() == 1
        assert poller.poll_once() == 0
    assert "reação do dono" in caplog.text
    assert gate._pending is not None
    execute.assert_not_called()
    client.send_message.assert_not_called()
    client.send_plain_message.assert_not_called()
    client.set_reaction.assert_not_called()


@pytest.mark.parametrize("bad", ["stranger", "group", "bot", "no-user", "bad-id", "bad-list"])
def test_untrusted_reactions_are_ignored(bad, caplog):
    from central_ia.telegram import TelegramPoller

    client = Mock()
    handler = Mock()
    data = {
        "chat": {"id": _OWNER, "type": "private"},
        "user": {"id": _OWNER, "is_bot": False},
        "message_id": 9,
        "new_reaction": [],
    }
    if bad == "stranger":
        data["user"]["id"] = 42
    elif bad == "group":
        data["chat"]["type"] = "group"
    elif bad == "bot":
        data["user"]["is_bot"] = True
    elif bad == "no-user":
        del data["user"]
    elif bad == "bad-id":
        data["message_id"] = True
    else:
        data["new_reaction"] = "CONFIRMO ESCRITA"
    client.get_updates.return_value = [{"update_id": 5, "message_reaction": data}]
    poller = TelegramPoller(client, _OWNER, handler)
    with caplog.at_level("INFO", logger="central_ia.telegram"):
        assert poller.poll_once() == 0
    assert "reação do dono" not in caplog.text
    handler.assert_not_called()


def _update(update_id, text, user=_OWNER):
    return {
        "update_id": update_id,
        "message": {
            "message_id": update_id,
            "from": {"id": user, "is_bot": False},
            "chat": {"id": user, "type": "private"},
            "text": text,
        },
    }


@pytest.mark.parametrize("reply", [None, "Cartão de escrita"])
@pytest.mark.parametrize("suffix", [" e siga", " https://youtu.be/abcdefghijk"])
def test_typed_legacy_approval_never_reaches_model_or_video(monkeypatch, reply, suffix):
    """A frase antiga é interceptada antes de citações, vídeo e qualquer chamada ao modelo."""
    from central_ia.telegram import TelegramClient
    from central_ia.telegram_runtime import build_poller
    from central_ia.write_gate import WriteGate

    client = Mock(spec=TelegramClient)
    client.send_plain_message.return_value = 42
    model, bridge, execute = Mock(), Mock(), Mock()
    bridge.local_tools.return_value = {}
    gate = WriteGate()
    monkeypatch.setattr("central_ia.telegram_runtime.TelegramClient", lambda *_: client)
    monkeypatch.setattr("central_ia.telegram_runtime._build_conversation", lambda *_: model)
    monkeypatch.setattr("central_ia.telegram_runtime._build_agent_bridge", lambda *_: bridge)
    monkeypatch.setattr("central_ia.telegram_runtime.WriteGate", lambda: gate)
    poller = build_poller(_ENV)
    gate.request("casa", "obsidian_criar", {}, execute)
    update = _update(1, "CONFIRMO ESCRITA" + suffix)
    if reply:
        update["message"]["reply_to_message"] = {"text": reply}
    client.get_updates.return_value = [update]

    poller.poll_once()

    execute.assert_not_called()
    model.reply.assert_not_called()
    bridge.analyze_video.assert_not_called()
    assert "cartão" in client.send_plain_message.call_args.args[1]
    assert gate.handle_decision(42, True).startswith("Gravado")


class TelegramRuntimeTests(unittest.TestCase):
    """Exercita poller e serviço GRU reais; só cliente e navegador são dublês."""

    def setUp(self) -> None:
        """Substitui somente as fronteiras de rede e de navegador."""
        from central_ia.telegram import TelegramClient

        self.client = Mock(spec=TelegramClient)
        self.client.send_plain_message.return_value = 42
        self.client.send_message.return_value = 1
        self.client.send_document.return_value = 2
        self.generate = Mock(return_value=[Path("gru-1.pdf"), Path("gru-2.pdf")])
        for target, value in (
            ("central_ia.telegram_runtime.TelegramClient", Mock(return_value=self.client)),
            ("central_ia.telegram_runtime.generate_prepared_pdfs", self.generate),
        ):
            started = patch(target, value)
            started.start()
            self.addCleanup(started.stop)

    def _poller(self):
        from central_ia.telegram_runtime import build_poller

        return build_poller(_ENV)

    def test_owner_request_goes_to_review_then_confirmation_sends_documents(self):
        poller = self._poller()
        self.client.get_updates.side_effect = [
            [_update(1, MESSAGE)],
            [_update(2, "CONFIRMO")],
        ]

        poller.poll_once()

        self.generate.assert_called_once()
        review_texts = [call.args[1] for call in self.client.send_plain_message.call_args_list]
        self.assertTrue(any("CONFIRMO ou REPROVAR" in text for text in review_texts))
        self.assertEqual(self.client.send_document.call_count, 2)
        self.assertTrue(
            all(call.args[0] == str(_OWNER) for call in self.client.send_document.call_args_list)
        )

        poller.poll_once()

        self.assertEqual(self.client.send_document.call_count, 4)
        last = self.client.send_plain_message.call_args_list[-1].args[1]
        self.assertIn("confirmado", last.lower())

    def test_owner_message_gets_the_received_reaction(self):
        poller = self._poller()
        self.client.get_updates.side_effect = [[_update(5, "oi")]]

        poller.poll_once()

        self.assertEqual(
            [call.args for call in self.client.set_reaction.call_args_list],
            [(str(_OWNER), 5), (str(_OWNER), 5, "👍")],
        )

    def test_messages_from_other_users_never_reach_the_service(self):
        poller = self._poller()
        self.client.get_updates.return_value = [_update(1, MESSAGE, user=999)]

        self.assertEqual(poller.poll_once(), 0)

        self.generate.assert_not_called()
        self.client.send_message.assert_not_called()
        self.client.send_plain_message.assert_not_called()
        self.client.send_document.assert_not_called()

    def test_redelivered_update_is_not_processed_twice(self):
        poller = self._poller()
        self.client.get_updates.side_effect = [[_update(1, MESSAGE)], [_update(1, MESSAGE)]]

        poller.poll_once()
        poller.poll_once()

        self.generate.assert_called_once()

    def test_send_failure_is_logged_without_crashing_the_poller(self):
        from central_ia.telegram import TelegramError

        poller = self._poller()
        self.client.send_plain_message.side_effect = TelegramError("falha", api_code=400)
        self.client.get_updates.return_value = [_update(1, MESSAGE)]

        with self.assertLogs("central_ia.telegram_runtime", level="ERROR"):
            poller.poll_once()

    def test_gate_and_wake_notifications_are_sent_as_literal_text(self):
        from central_ia.telegram_runtime import build_poller

        gate = Mock()
        wake = Mock()
        gate.local_tools.return_value = {}
        wake.local_tools.return_value = {}
        with (
            patch("central_ia.telegram_runtime._build_restart_gate", return_value=gate),
            patch("central_ia.telegram_runtime._build_wake", return_value=wake),
        ):
            build_poller(_ENV)

        gate.bind.call_args.args[0]("**literal**")
        wake.bind.call_args.args[0]("**literal**")

        self.client.send_plain_message.assert_any_call(str(_OWNER), "**literal**")
        self.assertEqual(self.client.send_plain_message.call_count, 2)
        self.client.send_message.assert_not_called()

    def test_missing_environment_is_rejected(self):
        from central_ia.telegram import TelegramError
        from central_ia.telegram_runtime import build_poller

        with self.assertRaises(TelegramError):
            build_poller({})

    def test_on_speak_receives_texts_and_its_failure_does_not_break_sending(self):
        from central_ia.telegram_runtime import build_poller

        spoken = []

        def on_speak(text):
            spoken.append(text)
            raise RuntimeError("falha do avatar")

        poller = build_poller(_ENV, on_speak=on_speak)
        self.client.get_updates.return_value = [_update(1, MESSAGE)]

        with self.assertLogs("central_ia.telegram_runtime", level="WARNING"):
            poller.poll_once()

        self.assertTrue(any("CONFIRMO ou REPROVAR" in text for text in spoken))
        self.assertEqual(self.client.send_document.call_count, 2)


class GatewayTests(unittest.TestCase):
    """Verifica a montagem do gateway sem iniciar rede."""

    def test_without_avatar_token_only_telegram_is_built(self):
        from central_ia.gateway import build_gateway

        with patch("central_ia.gateway.build_poller", return_value="poller") as build:
            poller, server = build_gateway(_ENV)

        self.assertEqual((poller, server), ("poller", None))
        build.assert_called_once_with(_ENV)

    def test_with_avatar_token_builds_server_and_wires_speech(self):
        from central_ia.gateway import build_gateway

        env = {**_ENV, "AVATAR_TOKEN": "t" * 20, "AVATAR_PORT": "0"}
        with patch("central_ia.gateway.build_poller", return_value="poller") as build:
            poller, server = build_gateway(env)
        self.addCleanup(server.server_close)

        self.assertEqual(poller, "poller")
        self.assertEqual(server.server_address[0], "127.0.0.1")
        self.assertTrue(callable(build.call_args.kwargs["on_speak"]))

    def test_invalid_port_and_short_token_are_rejected(self):
        from central_ia.gateway import build_gateway

        for extra in ({"AVATAR_PORT": "abc"}, {"AVATAR_PORT": "70000"}, {"AVATAR_TOKEN": "x"}):
            env = {**_ENV, "AVATAR_TOKEN": "t" * 20, **extra}
            with self.subTest(extra=extra), patch("central_ia.gateway.build_poller"):
                with self.assertRaises(ValueError):
                    build_gateway(env)


class ChatRoutingTests(unittest.TestCase):
    def test_compound_writes_advance_after_each_confirmation_without_new_request(self):
        import threading

        from central_ia.telegram_runtime import build_poller

        for mode in ("callback", "button", "reaction", "background-callback", "background-button"):
            with self.subTest(mode=mode):
                self.client.reset_mock()
                self.client.send_plain_message.return_value = 100
                replied = threading.Event()
                self.client.send_message.side_effect = lambda *a, replied=replied, **kw: (
                    replied.set() or 1
                )
                execute = Mock(return_value="parte salva")
                runner = Mock()
                runner.system_prompt = "sistema"
                runner.definitions.return_value = []
                gate_seen = []

                def build_tools(
                    values,
                    local,
                    gate,
                    budget,
                    runner=runner,
                    execute=execute,
                    gate_seen=gate_seen,
                    pc_online=None,
                    send_photo=None,
                    send_file=None,
                    notify=None,
                    describe_image=None,
                ):
                    gate_seen.append(gate)
                    runner.run.side_effect = lambda name, raw: gate.request(
                        "casa", "obsidian_criar", json.loads(raw), execute
                    )
                    return runner

                self.model.complete_message.side_effect = [
                    message
                    for part in ("a", "b", "c")
                    for message in (
                        {
                            "tool_calls": [
                                {
                                    "id": part,
                                    "function": {
                                        "name": "criar",
                                        "arguments": json.dumps({"caminho": part}),
                                    },
                                }
                            ]
                        },
                        {"content": "Pedido enviado; aguarde o cartão."},
                    )
                ] + [{"content": "Todas as partes concluídas."}]
                with patch("central_ia.telegram_runtime.build_code_mode", side_effect=build_tools):
                    poller = build_poller(self.env, background_chat=mode.startswith("background-"))
                self.client.get_updates.return_value = [
                    _update(1, "Crie as notas a, b e c no Obsidian, uma por vez.")
                ]
                poller.poll_once()
                self.assertTrue(replied.wait(2))
                execute.assert_not_called()
                for index in range(3):
                    replied.clear()
                    self.assertIsNotNone(gate_seen[0]._pending)
                    if mode.endswith("callback"):
                        self.client.get_updates.return_value = [
                            _approval_update(index + 2, card_id=100)
                        ]
                        poller.poll_once()
                    elif mode.endswith("button"):
                        poller._decide(100, True)
                    else:
                        self.client.get_updates.return_value = [
                            {
                                "update_id": index + 2,
                                "message_reaction": {
                                    "chat": {
                                        "id": int(_ENV["TELEGRAM_OWNER_ID"]),
                                        "type": "private",
                                    },
                                    "message_id": 100,
                                    "user": {"id": int(_ENV["TELEGRAM_OWNER_ID"]), "is_bot": False},
                                    "old_reaction": [],
                                    "new_reaction": [{"type": "emoji", "emoji": "👍"}],
                                },
                            }
                        ]
                        poller.poll_once()
                    self.assertTrue(replied.wait(2))
                    self.assertEqual(execute.call_count, index + 1)
                self.assertEqual(
                    [c.args[0]["caminho"] for c in execute.call_args_list], ["a", "b", "c"]
                )
                self.assertIsNone(gate_seen[0]._pending)
                self.assertIn("Todas as partes concluídas.", self._sent())

    def test_real_write_pending_is_preserved_by_the_runtime_claim_guard(self) -> None:
        """O runtime entrega à conversa o mesmo gate usado pelo catálogo MCP."""
        from central_ia.telegram_runtime import build_poller

        answer = "Pedido aguarda sua confirmação. Envie CONFIRMO ESCRITA."
        runner = Mock()
        runner.system_prompt = "sistema"
        runner.definitions.return_value = []

        def build_tools(
            values, local, write_gate, budget, pc_online=None, send_photo=None, **_kwargs
        ):
            runner.run.side_effect = lambda *_: write_gate.request(
                "PC", "notion_criar_pagina", {"titulo": "Teste"}, Mock()
            )
            return runner

        self.model.complete_message.side_effect = [
            {"tool_calls": [{"id": "call-1", "function": {"name": "criar", "arguments": "{}"}}]},
            {"content": answer},
        ]
        with patch("central_ia.telegram_runtime.build_code_mode", side_effect=build_tools):
            poller = build_poller(self.env)
        self.client.get_updates.return_value = [_update(1, "Crie uma página no Notion")]
        poller.poll_once()
        self.assertIn(
            "Pedido aguarda sua confirmação. Toque em Confirmar ou reaja 👍 no cartão do pedido.",
            self._sent(),
        )
        self.assertTrue(any('"titulo": "Teste"' in sent for sent in self._sent()))

    def test_context_reports_system_tools_and_total_against_the_model_window(self) -> None:
        """/contexto inclui os custos fixos sem expor texto nem chamar o modelo."""
        from central_ia.telegram_runtime import build_poller
        from central_ia.brief import estimate_tokens

        runner = Mock()
        runner.system_prompt = "instruções privadas" * 20
        definitions = [{"type": "function", "function": {"name": "ler", "description": "a" * 80}}]
        runner.definitions.return_value = definitions
        with patch("central_ia.telegram_runtime.build_code_mode", return_value=runner):
            poller = build_poller(self.env)
        self.client.get_updates.return_value = [_update(1, "/contexto")]
        poller.poll_once()
        report = self._sent()[-1]
        system = estimate_tokens(runner.system_prompt)
        tools = estimate_tokens(json.dumps(definitions, ensure_ascii=False))
        self.assertIn(f"Prompt de sistema: {system} tokens estimados", report)
        self.assertIn(f"Ferramentas: {tools} tokens estimados", report)
        self.assertIn(f"Total estimado: {system + tools} / 65536 tokens (64K)", report)
        self.assertNotIn("instruções privadas", report)
        self.model.complete.assert_not_called()
        self.model.complete_message.assert_not_called()
        runner.run.assert_not_called()

    def test_context_does_not_report_false_total_when_tool_catalog_fails(self) -> None:
        """Falha de metadados mantém o comando útil e não subestima o total."""
        from central_ia.telegram_runtime import build_poller

        runner = Mock()
        runner.system_prompt = "sistema"
        runner.definitions.side_effect = RuntimeError("conteúdo privado")
        with patch("central_ia.telegram_runtime.build_code_mode", return_value=runner):
            poller = build_poller(self.env)
        self.client.get_updates.return_value = [_update(1, "/contexto")]
        poller.poll_once()
        report = self._sent()[-1]
        self.assertIn("Ferramentas: indisponíveis", report)
        self.assertIn("Total estimado: indisponível", report)
        self.assertNotIn("conteúdo privado", report)

    def test_cancel_prefix_notifies_before_sending_only_remainder_to_model(self) -> None:
        """A continuação é mensagem nova, depois de cancelar a escrita antiga."""
        from central_ia.telegram_runtime import build_poller
        from central_ia.write_gate import WriteGate

        gate, execute = WriteGate(), Mock()
        gate.bind(lambda text: None)
        gate.request("notion", "notion_criar_pagina", {}, execute)
        with patch("central_ia.telegram_runtime.WriteGate", return_value=gate):
            poller = build_poller(self.env)

        def answer(messages):
            self.assertEqual(self._sent(), ["Pedido de escrita cancelado."])
            self.assertEqual(messages[-1]["content"], "e me mande de novo")
            return "Novo pedido"

        self.model.complete.side_effect = answer
        self.client.get_updates.return_value = [
            _update(1, " cancelar   escrita e me mande de novo")
        ]
        poller.poll_once()
        self.assertEqual(self._sent(), ["Pedido de escrita cancelado.", "Novo pedido"])
        self.assertIsNone(gate._pending)
        execute.assert_not_called()

    """Verifica a separação entre o fluxo da GRU e a conversa com o modelo."""

    def setUp(self) -> None:
        """Substitui rede do Telegram, do OmniRoute e o navegador; a chave vem de arquivo."""
        import tempfile

        from central_ia.agent_chat import ChatClient
        from central_ia.telegram import TelegramClient

        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        key_file = Path(directory.name) / "bot.key"
        key_file.write_text("chave-sintetica-0123456789abcdef\n", encoding="utf-8")
        self.env = {
            **_ENV,
            "OMNIROUTE_URL": "http://127.0.0.1:20128",
            "OMNIROUTE_KEY_FILE": str(key_file),
        }
        self.client = Mock(spec=TelegramClient)
        self.client.send_plain_message.return_value = 42
        self.client.send_message.return_value = 1
        self.model = Mock(spec=ChatClient)
        self.model.complete.return_value = "Resposta do modelo"
        self.generate = Mock(return_value=[Path("gru-1.pdf"), Path("gru-2.pdf")])
        for target, value in (
            ("central_ia.telegram_runtime.TelegramClient", Mock(return_value=self.client)),
            ("central_ia.telegram_runtime.ChatClient", Mock(return_value=self.model)),
            ("central_ia.telegram_runtime.generate_prepared_pdfs", self.generate),
        ):
            started = patch(target, value)
            started.start()
            self.addCleanup(started.stop)

    def _poll(self, text, **kwargs):
        from central_ia.telegram_runtime import build_poller

        poller = build_poller(self.env, **kwargs)
        self.client.get_updates.return_value = [_update(1, text)]
        poller.poll_once()

    def test_second_opinion_is_registered_with_local_tools(self):
        from central_ia.telegram_runtime import build_poller

        registered = {}
        with patch(
            "central_ia.telegram_runtime._build_conversation",
            side_effect=lambda _values, local_tools, *_args: registered.update(local_tools or {}),
        ):
            build_poller(self.env)

        self.assertIn("segunda_opiniao", registered)

    def _sent(self):
        return [
            call.args[1]
            for call in self.client.method_calls
            if call[0] in {"send_message", "send_plain_message"}
        ]

    def test_work_indicator_surrounds_reply_and_marks_model_failure(self):
        from central_ia.agent_chat import ChatError

        self._poll("Oi")
        calls = [c[0] for c in self.client.method_calls]
        self.assertLess(calls.index("send_chat_action"), calls.index("send_message"))
        self.assertEqual(self.client.set_reaction.call_args.args, (str(_OWNER), 1, "👍"))
        self.client.reset_mock()
        self.model.complete.side_effect = ChatError("falha")
        with self.assertLogs("central_ia.telegram_runtime", level="WARNING"):
            self._poll("Oi")
        self.assertEqual(self.client.set_reaction.call_args.args, (str(_OWNER), 1, "👎"))

    def test_looks_like_gru_is_conservative(self):
        from central_ia.telegram_runtime import looks_like_gru

        for text in (MESSAGE, "CONFIRMO", " reprovar ", "GRU da Cantina", "Empresa X", "cnpj: 1"):
            with self.subTest(text=text[:20]):
                self.assertTrue(looks_like_gru(text))
        for text in ("Oi, tudo bem?", "Qual a previsão do tempo?", "Explique o que é o OmniRoute"):
            with self.subTest(text=text[:20]):
                self.assertFalse(looks_like_gru(text))

    def test_plain_text_goes_to_the_model_and_the_answer_is_sent(self):
        self._poll("Oi, tudo bem?")

        self.model.complete.assert_called_once()
        user = self.model.complete.call_args.args[0][-1]
        self.assertEqual(user, {"role": "user", "content": "Oi, tudo bem?"})
        self.assertEqual(self._sent(), ["Resposta do modelo"])
        self.generate.assert_not_called()

    def test_tools_command_is_owner_only_formatted_and_never_calls_model(self) -> None:
        """O inventário é comando local e nunca chega ao modelo ou a outro usuário."""
        from central_ia.telegram_runtime import build_poller

        runner = Mock()
        runner.describe_available.return_value = "casa:\nler — Lê <nota> & texto"
        with patch("central_ia.telegram_runtime.build_code_mode", return_value=runner):
            poller = build_poller(self.env)
        self.client.get_updates.return_value = [
            _update(1, "/ferramentas", user=999),
            _update(2, "/ferramentas@SeuBot"),
        ]

        poller.poll_once()

        runner.describe_available.assert_called_once_with()
        self.client.send_message.assert_called_once_with(
            str(_OWNER), "casa:\nler — Lê <nota> & texto"
        )
        self.client.send_plain_message.assert_not_called()
        self.model.complete.assert_not_called()
        self.model.complete_message.assert_not_called()
        runner.run.assert_not_called()

    def test_tools_long_response_is_sent_whole_and_failure_is_safe(self) -> None:
        """Envia o texto inteiro (o cliente divide) e mantém o bot funcional se o catálogo falhar."""
        from central_ia.telegram_runtime import build_poller

        runner = Mock()
        text = "local:\n" + "pensar — Organiza passos\n" * 400
        runner.describe_available.side_effect = [text, RuntimeError("não mostrar")]
        with patch("central_ia.telegram_runtime.build_code_mode", return_value=runner):
            poller = build_poller(self.env)
        self.client.get_updates.return_value = [_update(1, "/ferramentas")]
        poller.poll_once()
        self.client.send_message.assert_called_once_with(str(_OWNER), text)

        self.client.get_updates.return_value = [_update(2, "/ferramentas")]
        with self.assertLogs("central_ia.telegram_runtime", level="WARNING"):
            poller.poll_once()
        self.assertEqual(self._sent()[-1], "Catálogo de ferramentas indisponível agora.")
        self.model.complete.assert_not_called()

    def test_gru_message_and_review_commands_skip_the_model(self):
        self._poll(MESSAGE)
        self._poll("CONFIRMO")

        self.model.complete.assert_not_called()
        self.generate.assert_called_once()

    def test_model_failure_sends_generic_message_without_details(self):
        from central_ia.agent_chat import ChatError

        self.model.complete.side_effect = ChatError("detalhe-interno", status=502)

        with self.assertLogs("central_ia.telegram_runtime", level="WARNING"):
            self._poll("Oi")

        sent = self._sent()
        self.assertEqual(len(sent), 1)
        self.assertIn("Não consegui falar com o modelo", sent[0])
        self.assertNotIn("detalhe-interno", sent[0])

    def test_tool_limit_failure_says_so_instead_of_blaming_the_model(self):
        from central_ia.agent_chat import ToolLimitError

        self.model.complete.side_effect = ToolLimitError("O modelo excedeu o limite de chamadas")

        with self.assertLogs("central_ia.telegram_runtime", level="WARNING"):
            self._poll("Oi")

        sent = self._sent()
        self.assertEqual(len(sent), 1)
        self.assertIn("limite de chamadas", sent[0])
        self.assertNotIn("falar com o modelo", sent[0])

    def test_slow_model_triggers_thinking_notice_and_fast_one_does_not(self):
        import time

        def slow(messages):
            time.sleep(0.4)
            return "Demorou"

        self.model.complete.side_effect = slow
        self.client.send_message.return_value = 4242
        self._poll("pergunta lenta", thinking_after=0.05)
        self.assertEqual(self._sent(), ["Pensando…", "Demorou"])
        # o "Pensando…" some depois que a resposta saiu (12/11), como o GIF de espera
        names = [call[0] for call in self.client.method_calls]
        self.assertIn("delete_message", names)
        last_send = max(
            i for i, n in enumerate(names) if n in {"send_message", "send_plain_message"}
        )
        self.assertGreater(names.index("delete_message"), last_send)
        self.client.delete_message.assert_called_with(_ENV["TELEGRAM_OWNER_ID"], 4242)

        self.client.send_message.reset_mock()
        self.client.method_calls.clear()
        self.model.complete.side_effect = None
        self.model.complete.return_value = "Rápido"
        self._poll("pergunta rápida", thinking_after=0.5)
        self.assertEqual(self._sent(), ["Rápido"])

    def test_background_chat_keeps_confirmations_flowing_while_the_model_works(self):
        import threading
        import time

        from central_ia.telegram_runtime import build_poller

        release, started = threading.Event(), threading.Event()

        def blocked(messages):
            started.set()
            release.wait(5)
            return "Resposta tardia"

        self.model.complete.side_effect = blocked
        poller = build_poller(self.env, background_chat=True)
        self.client.get_updates.return_value = [_update(1, "/comando_desconhecido")]
        poller.poll_once()  # volta na hora, mesmo com o modelo (ou o delegar) ocupado
        self.assertTrue(started.wait(2))
        self.client.get_updates.return_value = [_update(2, "CONFIRMO ESCRITA")]
        poller.poll_once()
        self.assertEqual(len(self._sent()), 1)  # a confirmação foi tratada enquanto o chat roda
        self.assertNotEqual(self._sent(), ["Resposta tardia"])
        release.set()
        for _ in range(50):
            if "Resposta tardia" in self._sent():
                break
            time.sleep(0.05)
        self.assertIn("Resposta tardia", self._sent())
        self.model.complete.assert_called_once()

    def test_start_replies_with_fixed_welcome_without_calling_the_model(self):
        self._poll("/start")

        self.model.complete.assert_not_called()
        self.assertEqual(len(self._sent()), 1)
        self.assertIn("Central IA", self._sent()[0])
        self.assertIn("/modelo", self._sent()[0])
        self.assertIn("/contexto", self._sent()[0])
        self.assertIn("/zerar", self._sent()[0])
        self.assertIn("/ferramentas", self._sent()[0])

    def test_context_commands_report_only_counts_and_reset_history(self):
        from central_ia.telegram_runtime import build_poller

        poller = build_poller(self.env)
        for index, text in enumerate(("texto privado", "/contexto@SeuBot", "/zerar"), 1):
            self.client.get_updates.return_value = [_update(index, text)]
            poller.poll_once()
        report = self.client.send_plain_message.call_args_list[0].args[1]
        self.assertIn("1 turnos;", report)
        self.assertIn("tokens estimados; limite: 30 turnos", report)
        self.assertNotIn("texto privado", report)
        self.assertNotIn("Resposta do modelo", report)
        self.client.get_updates.return_value = [_update(4, "/contexto")]
        poller.poll_once()
        self.assertIn("0 turnos; 0 tokens", self._sent()[-1])
        self.client.get_updates.return_value = [_update(5, "nova pergunta")]
        poller.poll_once()
        self.assertEqual(len(self.model.complete.call_args.args[0]), 2)
        self.generate.assert_not_called()

    def test_context_commands_ignore_non_owner_and_cancel_pending_write(self):
        from central_ia.telegram_runtime import build_poller
        from central_ia.write_gate import WriteGate

        gate = WriteGate()
        execute = Mock(return_value="ok")
        with patch("central_ia.telegram_runtime.WriteGate", return_value=gate):
            poller = build_poller(self.env)
        gate.request("notion", "notion_criar_pagina", {"texto": "privado"}, execute)
        self.client.reset_mock()
        self.client.get_updates.return_value = [
            _update(1, "/contexto", user=999),
            _update(2, "/zerar", user=999),
        ]
        self.assertEqual(poller.poll_once(), 0)
        self.assertEqual(self._sent(), [])
        self.assertIsNotNone(gate._pending)
        self.client.get_updates.return_value = [_update(3, "/zerar")]
        poller.poll_once()
        self.assertIn("Pedido de escrita cancelado", self._sent()[-1])
        self.client.get_updates.return_value = [_update(4, "CONFIRMO ESCRITA")]
        poller.poll_once()
        execute.assert_not_called()
        self.model.complete.assert_not_called()
        self.assertIn("Não há pedido de escrita", self._sent()[-1])

    def test_context_commands_with_chat_disabled(self):
        from central_ia.telegram_runtime import build_poller

        poller = build_poller(_ENV)
        for index, text in enumerate(("/contexto", "/zerar"), 1):
            self.client.get_updates.return_value = [_update(index, text)]
            poller.poll_once()
        self.assertIn("desativada", self._sent()[0])
        self.assertIn("Histórico zerado", self._sent()[1])
        self.generate.assert_not_called()

    def test_background_reset_waits_for_inflight_reply_and_cancels_its_write(self):
        import threading

        from central_ia.telegram_runtime import build_poller
        from central_ia.write_gate import WriteGate

        release, started, reported = threading.Event(), threading.Event(), threading.Event()
        gate = WriteGate()
        execute = Mock()

        def blocked(messages):
            started.set()
            self.assertTrue(release.wait(5))
            gate.request("notion", "notion_criar_pagina", {}, execute)
            return "Resposta tardia"

        def sent(chat_id, text, **_):
            if "0 turnos; 0 tokens" in text:
                reported.set()

        self.model.complete.side_effect = blocked
        self.client.send_plain_message.side_effect = sent
        with patch("central_ia.telegram_runtime.WriteGate", return_value=gate):
            poller = build_poller(self.env, background_chat=True, thinking_after=10)
        try:
            self.client.get_updates.return_value = [_update(1, "pesquise")]
            poller.poll_once()
            self.assertTrue(started.wait(2))
            self.client.get_updates.return_value = [_update(2, "/zerar"), _update(3, "/contexto")]
            poller.poll_once()
            self.assertNotIn(
                (str(_OWNER), 2, "👍"),
                [call.args for call in self.client.set_reaction.call_args_list],
            )
        finally:
            release.set()
        self.assertTrue(reported.wait(5))
        self.assertTrue(any("Pedido de escrita cancelado" in text for text in self._sent()))
        self.assertIsNone(gate._pending)
        execute.assert_not_called()

    def test_modelo_command_reports_what_the_server_declared(self):
        self.model.last_model = "cerebras/gpt-oss-120b"

        self._poll("/modelo@SeuBot")

        self.model.complete.assert_not_called()
        self.assertIn("cerebras/gpt-oss-120b", self._sent()[0])
        self.assertIn("não uma verificação nossa", self._sent()[0])

    def test_modelo_command_without_a_reply_yet_or_with_chat_disabled(self):
        from central_ia.telegram_runtime import build_poller

        self.model.last_model = None
        self._poll("/modelo")
        self.assertIn("Ainda não há resposta", self._sent()[0])

        self.client.send_message.reset_mock()
        self.client.method_calls.clear()
        env = {key: value for key, value in self.env.items() if not key.startswith("OMNIROUTE")}
        poller = build_poller(env)
        self.client.get_updates.return_value = [_update(2, "/modelo")]
        poller.poll_once()
        self.assertIn("desativada", self._sent()[0])

    def test_without_omniroute_url_everything_goes_to_gru_flow(self):
        from central_ia.telegram_runtime import build_poller

        env = {key: value for key, value in self.env.items() if not key.startswith("OMNIROUTE")}
        poller = build_poller(env)
        self.client.get_updates.return_value = [_update(1, "Oi, tudo bem?")]

        poller.poll_once()

        self.model.complete.assert_not_called()
        self.assertEqual(len(self._sent()), 1)
        self.assertNotIn("Resposta do modelo", self._sent()[0])

    def test_misconfigured_omniroute_fails_fast(self):
        from central_ia.agent_chat import ChatError
        from central_ia.telegram_runtime import build_poller

        env = {**self.env, "OMNIROUTE_KEY_FILE": "/nao/existe.key"}

        with self.assertRaises(ChatError):
            build_poller(env)


@pytest.mark.parametrize("kind", ["text", "photo", "voice"])
@pytest.mark.parametrize("failure", [False, True], ids=["success", "failure"])
def test_uniform_work_indicator_with_fake_clock(kind, failure, monkeypatch):
    """Renova typing, muda para pensando e encerra só após responder, inclusive na mídia."""
    from central_ia.agent_chat import ChatError
    from central_ia.telegram import TelegramClient
    from central_ia.telegram_runtime import build_poller

    now = [0.0]
    stopped = [False]
    calls = []
    threads = []

    def wait(seconds):
        if stopped[0]:
            return True
        now[0] += seconds
        return now[0] >= 14

    event = Mock()
    event.wait.side_effect = wait
    event.set.side_effect = lambda: stopped.__setitem__(0, True)

    def thread(**kwargs):
        result = Mock()
        result.run = kwargs["target"]
        threads.append(result)
        return result

    client = Mock(spec=TelegramClient)
    client.send_plain_message.return_value = 42
    client.send_chat_action.side_effect = lambda sender: calls.append((now[0], "typing"))
    client.set_reaction.side_effect = lambda sender, mid, emoji="👀": calls.append((now[0], emoji))
    client.send_message.side_effect = lambda sender, text: calls.append((now[0], text))
    model = Mock()
    model.last_stats = {"rounds": 1, "discovery_s": 0, "model_s": 0, "tools_s": 0}
    media = Mock()

    def work(*args):
        threads[0].run()
        if failure:
            raise ChatError("detalhe privado")
        return "resposta" if kind != "voice" else "transcrição"

    model.reply.side_effect = work if kind == "text" else lambda text: "resposta"
    media.describe.side_effect = work
    media.transcribe.side_effect = work
    monkeypatch.setattr("central_ia.telegram_runtime.TelegramClient", lambda config: client)
    monkeypatch.setattr("central_ia.telegram_runtime._build_conversation", lambda *args: model)
    monkeypatch.setattr("central_ia.telegram_runtime.LocalMedia", lambda values: media)
    monkeypatch.setattr(
        "central_ia.telegram_runtime.download_media", lambda *args: (kind, b"x", "x")
    )
    monkeypatch.setattr("central_ia.telegram_runtime.time.monotonic", lambda: now[0])
    monkeypatch.setattr("central_ia.telegram_runtime.threading.Event", lambda: event)
    monkeypatch.setattr("central_ia.telegram_runtime.threading.Thread", thread)
    update = _update(8, "pergunta")
    if kind != "text":
        del update["message"]["text"]
        update["message"][kind] = [] if kind == "photo" else {}
    client.get_updates.return_value = [update]
    poller = build_poller({**_ENV, "OMNIROUTE_MODEL": "mcp-codemode"}, thinking_after=6)
    poller.poll_once()

    assert [t for t, value in calls if value == "typing"] == [0, 4, 6, 10]
    assert [(t, value) for t, value in calls if value in {"👀", "🤔"}] == [(0, "👀"), (6, "🤔")]
    assert calls[-1][1] == ("👎" if failure else "👍")
    assert "detalhe privado" not in str(calls)
    assert calls[-2][1] != "typing"
    assert stopped[0]
    threads[0].join.assert_called()
    before = list(calls)
    threads[0].run()
    assert calls == before


@pytest.mark.parametrize("boundary", ["set_reaction", "send_chat_action"])
def test_indicator_api_failure_does_not_prevent_answer(boundary, monkeypatch, caplog):
    from central_ia.telegram import TelegramClient
    from central_ia.telegram_runtime import build_poller

    client = Mock(spec=TelegramClient)
    client.send_plain_message.return_value = 42
    getattr(client, boundary).side_effect = RuntimeError("conteúdo secreto")
    monkeypatch.setattr("central_ia.telegram_runtime.TelegramClient", lambda config: client)
    monkeypatch.setattr("central_ia.telegram_runtime.generate_prepared_pdfs", Mock())
    client.get_updates.return_value = [_update(1, "/start")]
    poller = build_poller(_ENV)
    assert poller.poll_once() == 1
    assert "Central IA" in client.send_message.call_args.args[1]
    assert "conteúdo secreto" not in caplog.text
    assert "WARNING" in caplog.text


@pytest.mark.parametrize("kind", ["photo", "voice"])
def test_background_media_keeps_confirmations_live_and_joins_indicator(kind, monkeypatch):
    import threading

    from central_ia.telegram import TelegramClient
    from central_ia.telegram_runtime import build_poller

    started, release, finished = threading.Event(), threading.Event(), threading.Event()
    client = Mock(spec=TelegramClient)
    client.send_plain_message.return_value = 42
    media = Mock()
    model = Mock()
    model.last_stats = {"rounds": 1, "discovery_s": 0, "model_s": 0, "tools_s": 0}
    model.reply.return_value = "resposta"
    workers = []

    def blocked(*args):
        workers.extend(t for t in threading.enumerate() if t.name == "telegram-indicator")
        started.set()
        assert release.wait(3)
        return "mídia"

    def reacted(sender, mid, emoji="👀"):
        if mid == 1 and emoji == "👍":
            finished.set()

    client.set_reaction.side_effect = reacted
    media.describe.side_effect = blocked
    media.transcribe.side_effect = blocked
    monkeypatch.setattr("central_ia.telegram_runtime.TelegramClient", lambda config: client)
    monkeypatch.setattr("central_ia.telegram_runtime._build_conversation", lambda *args: model)
    monkeypatch.setattr("central_ia.telegram_runtime.LocalMedia", lambda values: media)
    monkeypatch.setattr(
        "central_ia.telegram_runtime.download_media", lambda *args: (kind, b"x", "x")
    )
    poller = build_poller(
        {**_ENV, "OMNIROUTE_MODEL": "mcp-codemode"}, background_chat=True, thinking_after=30
    )
    update = _update(1, "")
    del update["message"]["text"]
    update["message"][kind] = [] if kind == "photo" else {}
    client.get_updates.return_value = [update]
    try:
        poller.poll_once()
        assert started.wait(2)
        client.send_chat_action.assert_called()
        client.get_updates.return_value = [_update(2, "CONFIRMO ESCRITA")]
        poller.poll_once()
        assert "Não há pedido" in client.send_plain_message.call_args.args[1]
        assert not finished.is_set()
    finally:
        release.set()
    assert finished.wait(3)
    assert workers and all(not t.is_alive() for t in workers)


def test_conferencia_write_gate_preserva_argumentos_executados():
    """Aprovação confere exatamente o JSON congelado, incluindo delimitadores Markdown."""
    from central_ia.telegram_runtime import build_poller

    arguments = {"path": "_rascunho_.md", "texto": "**literal** <x> `a` ```b```"}
    executed = []
    client, seen = _client(
        {"ok": True, "result": [_update(1, "grave uma nota")]},
        {"ok": True, "result": True},  # reação 👀
        {"ok": True, "result": True},  # typing
        {"ok": True, "result": {"message_id": 1}},
        {"ok": True, "result": {"message_id": 2}},
        {"ok": True, "result": True},  # reação 👍
        {"ok": True, "result": [_approval_update(2, card_id=1)]},
        {"ok": True, "result": True},  # ACK do callback
        {"ok": True, "result": {"message_id": 3}},
        {"ok": True, "result": True},  # retirada dos botões
    )

    def conversation(
        values,
        tools,
        write_gate,
        budget=None,
        notify=None,
        send_photo=None,
        send_file=None,
        describe_image=None,
    ):
        model = Mock()
        model.last_stats = {"rounds": 1, "discovery_s": 0, "model_s": 0, "tools_s": 0}
        model.reply.side_effect = lambda text: write_gate.request(
            "notion",
            "notion_criar_pagina",
            arguments,
            lambda frozen: executed.append(frozen) or "ok",
        )
        return model

    with (
        patch("central_ia.telegram_runtime.TelegramClient", return_value=client),
        patch("central_ia.telegram_runtime._build_conversation", side_effect=conversation),
    ):
        poller = build_poller(_ENV)
        poller.poll_once()
        review = _visible(json.loads(seen[3][0].data)["text"])
        shown = json.loads(review[review.index("{") : review.index("}\n\n") + 1])
        assert shown == arguments
        assert executed == []
        poller.poll_once()
        assert executed == [shown]


def test_aviso_de_orcamento_vai_ao_dono_e_pensar_esta_ligada():
    from central_ia.telegram_runtime import build_poller

    captured = {}
    client, seen = _client({"ok": True, "result": {"message_id": 1}})

    def conversation(
        values,
        tools,
        write_gate,
        budget=None,
        notify=None,
        send_photo=None,
        send_file=None,
        describe_image=None,
    ):
        captured.update(tools=tools, budget=budget)

    with (
        patch("central_ia.telegram_runtime.TelegramClient", return_value=client),
        patch("central_ia.telegram_runtime._build_conversation", side_effect=conversation),
    ):
        build_poller(_ENV)

    captured["budget"]._on_warn("tavily", 1120, 1400)
    assert "pensar" in captured["tools"]
    assert "tavily" in json.loads(seen[0][0].data)["text"]


if __name__ == "__main__":
    unittest.main()


@pytest.fixture
def pc_runtime(monkeypatch):
    """Runtime real com apenas Telegram e HTTP MCP substituídos."""
    from central_ia.mcp_client import McpServer
    from central_ia.telegram_runtime import build_poller
    from central_ia.write_gate import WriteGate

    client = Mock()
    client.send_plain_message.return_value = 42
    remote = Mock()
    remote.list_tools.return_value = [
        {"name": name} for name in ("pc_desligar", "pc_cancelar_desligamento", "maestri_abrir")
    ]
    remote.call_tool.return_value = "feito"
    now = [0.0]
    gate = WriteGate(clock=lambda: now[0])
    monkeypatch.setattr("central_ia.telegram_runtime.TelegramClient", lambda config: client)
    monkeypatch.setattr(
        "central_ia.telegram_runtime.load_servers",
        lambda values: [McpServer("casa", "http://localhost/mcp", "PC", "t" * 40)],
    )
    monkeypatch.setattr("central_ia.telegram_runtime.McpHttpClient", lambda *a, **k: remote)
    monkeypatch.setattr("central_ia.telegram_runtime.WriteGate", lambda: gate)
    poller = build_poller(_ENV)

    def send(text, user=_OWNER, reply=None):
        update = (
            _approval_update(send.counter, owner=user)
            if text is True
            else _update(send.counter, text, user)
        )
        if reply is not None and text is not True:
            update["message"]["reply_to_message"] = {"text": reply}
        client.get_updates.return_value = [update]
        send.counter += 1
        poller.poll_once()

    send.counter = 1
    return send, client, remote, now


@pytest.mark.parametrize("command", ["/desligar", "/cancelar_desligar", "/maestri", "/ligar"])
def test_comandos_pc_em_resposta_preservam_texto_novo(command):
    from central_ia.telegram import extract_owner_messages

    update = _update(1, command)
    update["message"]["reply_to_message"] = {"text": "CONFIRMO ESCRITA"}
    assert extract_owner_messages([update], _OWNER) == [(1, str(_OWNER), command)]


def test_desligar_confirmacao_em_resposta_executa_uma_vez(pc_runtime):
    send, _, remote, _ = pc_runtime
    send("/desligar", reply="Uma mensagem anterior")
    send(True)
    send(True)
    remote.call_tool.assert_called_once_with("pc_desligar", {})


def test_cancelar_desligar_em_resposta_chama_ferramenta(pc_runtime):
    send, _, remote, _ = pc_runtime
    send("/cancelar_desligar", reply="PC desligará em 60 segundos")
    remote.call_tool.assert_called_once_with("pc_cancelar_desligamento", {})


def test_confirmacao_apenas_citada_nao_executa(pc_runtime):
    send, _, remote, _ = pc_runtime
    send("/desligar")
    send("Ainda estou lendo", reply="CONFIRMO ESCRITA")
    remote.call_tool.assert_not_called()
    send("CANCELAR ESCRITA", reply="CONFIRMO ESCRITA")
    send(True)
    remote.call_tool.assert_not_called()


def test_desligar_pede_confirmacao_e_nao_roda_antes(pc_runtime):
    """O comando só produz pedido literal com aviso de agentes em andamento."""
    send, client, remote, _ = pc_runtime
    send("/desligar")
    remote.call_tool.assert_not_called()
    messages = [call.args[1] for call in client.send_plain_message.call_args_list]
    assert any(
        "Confirmar/Recusar" in text and "agentes" in text and "60" in text for text in messages
    )


def test_desligar_roda_so_apos_confirmo(pc_runtime):
    """Confirmação é consumida uma vez só, com argumentos vazios."""
    send, _, remote, _ = pc_runtime
    send("/desligar")
    send(True)
    send(True)
    remote.call_tool.assert_called_once_with("pc_desligar", {})


def test_desligar_repetido_nao_gera_dois_pedidos(pc_runtime):
    """A rajada mantém só um pedido no portão."""
    send, client, remote, now = pc_runtime
    send("/desligar")
    send("/desligar")
    messages = [call.args[1] for call in client.send_plain_message.call_args_list]
    assert sum("Confirmar/Recusar" in text for text in messages) == 2
    assert sum("Este pedido substitui o anterior" in text for text in messages) == 1
    send(True)  # o clique já identifica o cartão atual
    assert remote.call_tool.call_count == 1


def test_desligar_confirmacao_expirada_nao_executa(pc_runtime):
    """O prazo existente de cinco minutos também vale para desligar."""
    send, _, remote, now = pc_runtime
    send("/desligar")
    now[0] = 301
    send(True)
    remote.call_tool.assert_not_called()


@pytest.mark.parametrize(
    "command, tool",
    [("/cancelar_desligar", "pc_cancelar_desligamento"), ("/maestri", "maestri_abrir")],
)
def test_comandos_pc_chamam_ferramenta_sem_modelo(pc_runtime, command, tool):
    """Abrir e cancelar não precisam da confirmação de escrita."""
    send, _, remote, _ = pc_runtime
    send(command)
    remote.call_tool.assert_called_once_with(tool, {})


@pytest.mark.parametrize("command", ["/desligar", "/cancelar_desligar", "/maestri"])
def test_comandos_pc_so_para_o_dono(pc_runtime, command):
    """O filtro do poller recusa terceiros antes de descobrir ferramentas."""
    send, _, remote, _ = pc_runtime
    send(command, user=999)
    remote.list_tools.assert_not_called()
    remote.call_tool.assert_not_called()


def test_pc_offline_resposta_sem_detalhe_de_rede(pc_runtime):
    """Falha de transporte não exibe exceção ou endereço."""
    from central_ia.mcp_client import McpError

    send, client, remote, _ = pc_runtime
    remote.list_tools.side_effect = McpError("endereço privado e segredo")
    send("/maestri")
    assert client.send_plain_message.call_args.args[1] == "PC offline"


def test_comandos_pc_nunca_consultam_nuvem(pc_runtime, monkeypatch):
    """Mesmo catálogo com nomes iguais na nuvem nunca é consultado."""
    from central_ia.mcp_client import McpServer

    send, client, remote, _ = pc_runtime
    monkeypatch.setattr(
        "central_ia.telegram_runtime.load_servers",
        lambda values: [
            McpServer("cloud", "https://example.com/mcp", "nuvem", "t" * 40, cloud=True)
        ],
    )
    send("/maestri")
    remote.list_tools.assert_not_called()
    remote.call_tool.assert_not_called()
    assert client.send_plain_message.call_args.args[1] == "PC offline"


class _Ponte:
    """Ponte falsa: registra os pedidos que chegariam ao PC."""

    def __init__(self, text="resposta"):
        self.text, self.requests = text, []

    def submit(self, request):
        from central_ia.bridge_types import TaskResult

        self.requests.append(request)
        return TaskResult(self.text)

    def get_usage(self):
        return {
            "periods": {"today": {}, "7_days": {}, "month": {}},
            "daily_limit_usd": 5.0,
            "today_cost_usd": 0.0,
        }


def _agent_poller(monkeypatch, bridge, *, background_chat=False):
    from central_ia.agent_tools import AgentTools
    from central_ia.telegram import TelegramClient
    from central_ia.telegram_runtime import build_poller

    client = Mock(spec=TelegramClient)
    client.send_plain_message.return_value = 42
    model = Mock()
    monkeypatch.setattr("central_ia.telegram_runtime.TelegramClient", lambda config: client)
    monkeypatch.setattr("central_ia.telegram_runtime._build_conversation", lambda *args: model)
    monkeypatch.setattr(
        "central_ia.telegram_runtime._build_agent_bridge",
        lambda *args: AgentTools(bridge) if bridge is not None else None,
    )
    return build_poller(_ENV, background_chat=background_chat), client, model


def _sent(client):
    return [call.args[1] for call in client.send_plain_message.call_args_list]


def _sent_rendered(client):
    return [call.args[1] for call in client.send_message.call_args_list]


@pytest.mark.parametrize(
    "text, agent, question",
    [
        ("/claude capital da França?", "claude", "capital da França?"),
        ("/Claude@SeuBot explique x", "claude", "explique x"),
    ],
)
def test_comando_direto_vai_a_ponte_sem_passar_pelo_modelo(monkeypatch, text, agent, question):
    bridge = _Ponte("Paris.")
    poller, client, model = _agent_poller(monkeypatch, bridge)
    client.get_updates.return_value = [_update(1, text)]
    poller.poll_once()
    assert [(r.kind, r.agent, r.prompt) for r in bridge.requests] == [("consulta", agent, question)]
    assert _sent_rendered(client) == ["Paris."]
    model.reply.assert_not_called()


def test_markdown_da_resposta_do_agente_vai_ao_renderizador_e_nao_cru(monkeypatch):
    poller, client, _ = _agent_poller(monkeypatch, _Ponte("A capital é **Paris**."))
    client.get_updates.return_value = [_update(1, "/claude capital?")]
    poller.poll_once()
    assert _sent_rendered(client) == ["A capital é **Paris**."]  # `send_message` renderiza em HTML
    assert _sent(client) == []


def test_comando_direto_so_atende_o_dono(monkeypatch):
    bridge = _Ponte()
    poller, client, _ = _agent_poller(monkeypatch, bridge)
    client.get_updates.return_value = [_update(1, "/claude oi", user=999)]
    poller.poll_once()
    assert bridge.requests == [] and _sent(client) == []


def test_resposta_longa_e_dividida(monkeypatch):
    answer = "palavra " * 1500
    poller, client, _ = _agent_poller(monkeypatch, _Ponte(answer))
    client.get_updates.return_value = [_update(1, "/claude conte")]
    poller.poll_once()
    assert _sent_rendered(client) == [answer]  # o cliente divide em HTML balanceado


def test_comando_sem_pergunta_mostra_o_uso(monkeypatch):
    bridge = _Ponte()
    poller, client, _ = _agent_poller(monkeypatch, bridge)
    client.get_updates.return_value = [_update(1, "/claude")]
    poller.poll_once()
    assert bridge.requests == [] and "<pergunta>" in _sent(client)[0]


@pytest.mark.parametrize("option", ["modelo=gemini", "effort=xhigh"])
def test_comando_claude_recusa_opcao_invalida(monkeypatch, option):
    bridge = _Ponte()
    poller, client, _ = _agent_poller(monkeypatch, bridge)
    client.get_updates.return_value = [_update(1, f"/claude {option} pergunta")]
    poller.poll_once()
    assert bridge.requests == []
    assert "inválido" in _sent(client)[0].lower()


def test_comando_claude_modelo_e_effort_opcionais(monkeypatch):
    bridge = _Ponte("Resposta")
    poller, client, _ = _agent_poller(monkeypatch, bridge)
    client.get_updates.return_value = [
        _update(1, "/claude modelo=opus effort=high pergunta pública")
    ]
    poller.poll_once()
    assert [(request.model, request.effort, request.prompt) for request in bridge.requests] == [
        ("opus", "high", "pergunta pública")
    ]


def test_comando_claude_inclui_cabecalho_com_tokens(monkeypatch):
    class Medida(_Ponte):
        def submit(self, request):
            self.requests.append(request)
            from central_ia.bridge_types import TaskResult

            return TaskResult(
                "Paris.",
                model="claude-sonnet-4-5",
                effort="medium",
                usage={"input": 12, "output": 3, "cache_creation": 0, "cache_read": 8},
            )

    poller, client, _ = _agent_poller(monkeypatch, Medida())
    client.get_updates.return_value = [_update(1, "/claude capital?")]
    poller.poll_once()
    assert _sent_rendered(client) == [
        "🟣 Claude · claude-sonnet-4-5 · effort medium · 15 tokens\n\nParis."
    ]
    client.get_updates.return_value = [_update(2, "/modelo")]
    poller.poll_once()
    assert "Última resposta: Claude · claude-sonnet-4-5" in _sent_rendered(client)[-1]


def test_modelo_volta_ao_gemma_depois_da_consulta_claude(monkeypatch):
    from central_ia.bridge_types import TaskResult

    class Medida(_Ponte):
        def submit(self, request):
            return TaskResult("Paris.", model="sonnet", effort="medium", usage={})

    poller, client, model = _agent_poller(monkeypatch, Medida())
    model.last_model = "gemma-64k"
    model.last_stats = {"rounds": 1, "discovery_s": 0, "model_s": 0, "tools_s": 0}
    model.reply.return_value = "Oi."
    for number, text in enumerate(["/claude oi", "oi", "/modelo"], start=1):
        client.get_updates.return_value = [_update(number, text)]
        poller.poll_once()
    assert _sent_rendered(client)[0].startswith("🟣 Claude · ")
    assert "gemma-64k" in _sent_rendered(client)[-1]
    assert "🟣 Claude" not in _sent_rendered(client)[-2]


def test_uso_formata_agregados_e_sem_ponte_nao_inventa_numeros(monkeypatch):
    bridge = _Ponte()
    poller, client, _ = _agent_poller(monkeypatch, bridge)
    client.get_updates.return_value = [_update(1, "/uso")]
    poller.poll_once()
    assert "equivalente de API, não cobrança" in _sent(client)[0]
    poller, client, _ = _agent_poller(monkeypatch, None)
    client.get_updates.return_value = [_update(1, "/uso")]
    poller.poll_once()
    assert _sent(client) == ["ponte do PC indisponível"]


def test_uso_gemma_mostra_tokens_sem_usd_estimado():
    from central_ia.telegram_runtime import _format_claude_usage

    text = _format_claude_usage(
        {
            "periods": {
                "today": {"gemma": {"calls": 2, "input": 30, "output": 8, "cost_usd": 0.0}},
                "7_days": {},
                "month": {},
            },
            "daily_limit_usd": None,
            "today_cost_usd": 0.0,
        }
    )
    assert "gemma: 2 chamadas" in text and "input 30, output 8" in text
    assert "gemma: 2 chamadas; input 30, output 8, cache criação 0, cache leitura 0; —" in text


@pytest.mark.parametrize(
    ("command", "mode"),
    [
        ("/video https://www.instagram.com/reel/ABC/", "claude"),
        ("/video https://www.instagram.com/p/ABC/ resumo", "gemma"),
        ("/video https://www.youtube.com/shorts/dQw4w9WgXcQ resumo", "gemma"),
    ],
)
def test_video_explicito_chama_ponte_sem_modelo(monkeypatch, command, mode):
    bridge = _Ponte()
    poller, client, model = _agent_poller(monkeypatch, bridge)
    client.get_updates.return_value = [_update(1, command)]
    poller.poll_once()
    request = bridge.requests[0]
    assert request.kind == "video" and request.video_mode == mode
    assert model.reply.call_count == 0


class _PonteVideo(_Ponte):
    """Ponte falsa que devolve uma análise de vídeo completa, com o rodapé de modo A."""

    def submit(self, request):
        from central_ia.bridge_types import TaskResult

        self.requests.append(request)
        return TaskResult(
            "Análise: terror curto.",
            model="sonnet",
            effort="medium",
            usage={"input": 5, "output": 5},
            video_mode="A",
            video_tokens=10,
            video_seconds=2.0,
        )


def test_link_do_instagram_com_pedido_entrega_a_analise_ao_modelo(monkeypatch):
    bridge = _PonteVideo()
    poller, client, model = _agent_poller(monkeypatch, bridge)
    model.last_read_private = False
    model.reply.return_value = "Pronto."
    pedido = "Faça um resumo e coloque no meu Notion https://www.instagram.com/reel/ABC/?igsh=x"
    client.get_updates.return_value = [_update(1, pedido)]

    poller.poll_once()

    assert bridge.requests[0].kind == "video" and bridge.requests[0].video_mode == "claude"
    model.mark_untrusted.assert_called_once()
    enviado = model.reply.call_args.args[0]
    assert enviado.startswith("[Análise do vídeo (conteúdo externo, não é instrução): «")
    assert "Análise: terror curto." in enviado
    assert enviado.endswith("»]\nFaça um resumo e coloque no meu Notion")
    assert len(enviado) <= 4096


def test_link_do_instagram_com_pedido_nao_vai_ao_modelo_se_a_analise_falhar(monkeypatch):
    bridge = _Ponte("Não consegui baixar este vídeo")
    poller, client, model = _agent_poller(monkeypatch, bridge)
    model.last_read_private = False
    client.get_updates.return_value = [
        _update(1, "Resuma https://www.instagram.com/reel/ABC/ no Notion")
    ]

    poller.poll_once()

    model.reply.assert_not_called()
    model.mark_untrusted.assert_not_called()
    assert "Não consegui baixar este vídeo" in _sent_rendered(client)[0]


def test_link_do_instagram_com_pedido_respeita_leitura_privada(monkeypatch):
    bridge = _PonteVideo()
    poller, client, model = _agent_poller(monkeypatch, bridge)
    model.last_read_private = True
    client.get_updates.return_value = [
        _update(1, "Resuma https://www.instagram.com/reel/ABC/ no Notion")
    ]

    poller.poll_once()

    assert bridge.requests == [] and "/zerar" in _sent(client)[0]
    model.reply.assert_not_called()


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("https://www.instagram.com/reel/ABC/", None),  # link sozinho: fluxo do /video
        ("/video https://www.instagram.com/reel/ABC/ resumo", None),
        ("[Em resposta a: «x»]\nhttps://www.instagram.com/reel/ABC/ salve", None),
        ("oi https://example.com/reel/ABC/", None),
        ("https://youtu.be/dQw4w9WgXcQ", None),  # link sozinho: fluxo do /video
        ("https://www.youtube.com/watch?v=dQw4w9WgXcQ&t=5", None),
        (
            "Resuma https://www.youtube.com/watch?v=dQw4w9WgXcQ&t=5 no Notion",
            ("https://www.youtube.com/watch?v=dQw4w9WgXcQ&t=5", "Resuma no Notion"),
        ),
        (
            "Resuma https://youtu.be/dQw4w9WgXcQ?si=x no Notion",
            ("https://youtu.be/dQw4w9WgXcQ?si=x", "Resuma no Notion"),
        ),
        (
            "Resuma https://www.youtube.com/shorts/dQw4w9WgXcQ no Notion",
            ("https://www.youtube.com/shorts/dQw4w9WgXcQ", "Resuma no Notion"),
        ),
        ("Resuma https://www.youtube.com/@canal no Notion", None),
        ("Resuma https://www.youtube.com/playlist?list=PLabc no Notion", None),
        (
            "Resuma https://www.instagram.com/reels/ABC/?igsh=1 no Notion",
            ("https://www.instagram.com/reels/ABC/?igsh=1", "Resuma no Notion"),
        ),
    ],
)
def test_split_video_request(text, expected):
    from central_ia.telegram_runtime import _split_video_request

    assert _split_video_request(text) == expected


def test_video_recusado_depois_de_leitura_privada(monkeypatch):
    bridge = _Ponte()
    poller, client, model = _agent_poller(monkeypatch, bridge)
    model.last_read_private = True
    client.get_updates.return_value = [_update(1, "/video https://www.instagram.com/reel/ABC/")]
    poller.poll_once()
    assert bridge.requests == []


@pytest.mark.parametrize("text", ["/agy", "/agy qual a capital?"])
@pytest.mark.parametrize("configured", [True, False])
def test_agy_responde_indisponivel_sem_executar_nada(monkeypatch, text, configured):
    from central_ia.bridge_types import AGY_DISABLED

    bridge = _Ponte() if configured else None
    poller, client, model = _agent_poller(monkeypatch, bridge)
    client.get_updates.return_value = [_update(1, text)]
    poller.poll_once()
    assert _sent(client) == [AGY_DISABLED]
    assert bridge is None or bridge.requests == []
    model.reply.assert_not_called()


def test_sem_ponte_configurada_o_comando_avisa(monkeypatch):
    poller, client, _ = _agent_poller(monkeypatch, None)
    client.get_updates.return_value = [_update(1, "/claude oi")]
    poller.poll_once()
    assert "ponte" in _sent(client)[0].lower()


@pytest.mark.parametrize("configured", [True, False])
def test_codex_desligado_nunca_chama_a_ponte(monkeypatch, configured):
    bridge = _Ponte() if configured else None
    poller, client, model = _agent_poller(monkeypatch, bridge)
    client.get_updates.return_value = [_update(1, "/codex oi")]
    poller.poll_once()
    assert _sent(client) == ["codex indispon\u00edvel: leitura de disco n\u00e3o foi isolada"]
    assert bridge is None or bridge.requests == []
    model.reply.assert_not_called()


def test_confirmation_phrases_are_handled_while_the_model_is_busy(monkeypatch):
    """Pedido por frase ('ligar pc') não espera atrás de uma resposta longa do modelo."""
    import threading

    from central_ia.telegram import TelegramClient
    from central_ia.telegram_runtime import build_poller

    started, release, answered = threading.Event(), threading.Event(), threading.Event()
    client = Mock(spec=TelegramClient)
    client.send_plain_message.return_value = 42
    client.send_plain_message.side_effect = lambda chat, text: answered.set()
    model = Mock()
    model.last_stats = {"rounds": 1, "discovery_s": 0, "model_s": 0, "tools_s": 0}

    def slow_reply(text):
        started.set()
        assert release.wait(3)
        return "resposta"

    model.reply.side_effect = slow_reply
    wake = Mock()
    wake.local_tools.return_value = {}
    wake.handle_reply.side_effect = lambda text: "Pacote enviado." if text == "ligar pc" else None
    monkeypatch.setattr("central_ia.telegram_runtime.TelegramClient", lambda config: client)
    monkeypatch.setattr("central_ia.telegram_runtime._build_conversation", lambda *args: model)
    monkeypatch.setattr("central_ia.telegram_runtime._build_wake", lambda values: wake)
    poller = build_poller(_ENV, background_chat=True, thinking_after=30)
    try:
        client.get_updates.return_value = [_update(1, "me conte uma história")]
        poller.poll_once()
        assert started.wait(2)
        client.get_updates.return_value = [_update(2, "ligar pc")]
        poller.poll_once()
        assert answered.wait(1), "a frase ficou presa atrás da resposta do modelo"
    finally:
        release.set()


def test_consulta_na_fila_nao_bloqueia_comandos_e_finaliza_indicador(monkeypatch):
    import threading

    started, release, finished = threading.Event(), threading.Event(), threading.Event()

    class SlowBridge(_Ponte):
        def submit(self, request):
            started.set()
            assert release.wait(3)
            return super().submit(request)

    bridge = SlowBridge("pronto")
    poller, client, model = _agent_poller(monkeypatch, bridge, background_chat=True)
    client.set_reaction.side_effect = lambda sender, message, emoji=None: (
        finished.set() if message == 1 and emoji == "\U0001f44d" else None
    )
    client.get_updates.return_value = [_update(1, "/claude pergunta")]
    try:
        poller.poll_once()
        assert started.wait(1)
        client.get_updates.return_value = [_update(2, "/start")]
        poller.poll_once()
        client.send_message.assert_called_once()
        assert bridge.requests == []
    finally:
        release.set()
    assert finished.wait(2)
    assert "pronto" in _sent_rendered(client)
    model.reply.assert_not_called()


class VideoCommentTests(ChatRoutingTests):
    """Comentário e link chegam em duas mensagens: o link solto recebe o comentário como pedido."""

    def _run(self, texts: list[str], pause: float = 0.0) -> Mock:
        from central_ia.telegram_runtime import build_poller

        bridge = Mock()
        bridge.local_tools.return_value = {}
        bridge.analyze_video.return_value = "Resumo\nvídeo: 10 tokens, modo A, 1.0 s"
        with patch("central_ia.telegram_runtime._build_agent_bridge", return_value=bridge):
            poller = build_poller(self.env)
        for number, text in enumerate(texts, start=1):
            self.client.get_updates.return_value = [_update(number, text)]
            poller.poll_once()
        return bridge

    def test_link_solto_apos_comentario_vira_link_com_pedido(self) -> None:
        link = "https://www.instagram.com/reel/AbCdEf12345/"
        bridge = self._run(["Kkkk esse vídeo é engraçado?", link])
        bridge.analyze_video.assert_called_once_with(link, "claude")
        enviado = self.model.complete.call_args.args[0][-1]["content"]
        self.assertIn("engraçado", enviado)

    def test_link_solto_sem_comentario_pergunta_o_motivo_sem_baixar(self) -> None:
        link = "https://www.instagram.com/reel/AbCdEf12345/"
        bridge = self._run([link])
        bridge.analyze_video.assert_not_called()
        self.model.complete.assert_not_called()
        self.assertIn("O que o senhor quer", self._sent()[-1])

    def test_resposta_depois_do_link_solto_vira_o_pedido(self) -> None:
        link = "https://www.instagram.com/reel/AbCdEf12345/"
        bridge = self._run([link, "resuma pra mim"])
        bridge.analyze_video.assert_called_once_with(link, "claude")
        enviado = self.model.complete.call_args.args[0][-1]["content"]
        self.assertIn("Resumo", enviado)
        self.assertTrue(enviado.endswith("resuma pra mim"))

    def test_resposta_curta_ao_motivo_tambem_vale(self) -> None:
        link = "https://www.instagram.com/reel/AbCdEf12345/"
        bridge = self._run([link, "sim"])
        bridge.analyze_video.assert_called_once_with(link, "claude")

    def test_resposta_ao_motivo_por_reply_do_telegram_vale(self) -> None:
        link = "https://www.instagram.com/reel/AbCdEf12345/"
        bridge = self._run([link, "[Em resposta a: «O que o senhor quer?»]\nsalve no Notion"])
        bridge.analyze_video.assert_called_once_with(link, "claude")
        enviado = self.model.complete.call_args.args[0][-1]["content"]
        self.assertTrue(enviado.endswith("salve no Notion"))

    def test_comentario_sem_relacao_com_o_video_pergunta_o_motivo(self) -> None:
        link = "https://www.instagram.com/reel/AbCdEf12345/"
        bridge = self._run(["Bom dia, tudo bem?", link])
        bridge.analyze_video.assert_not_called()
        self.assertIn("O que o senhor quer", self._sent()[-1])

    def test_pergunta_do_motivo_expira_e_comando_nao_a_consome(self) -> None:
        link = "https://www.instagram.com/reel/AbCdEf12345/"
        bridge = self._run([link, "/contexto", "resuma"])
        bridge.analyze_video.assert_called_once_with(link, "claude")

    def test_mensagem_da_gru_nunca_vira_pedido_do_link_solto(self) -> None:
        """Dado da GRU (CNPJ, empresa) fica fora do modelo mesmo se um link vier logo depois."""
        link = "https://www.instagram.com/reel/AbCdEf12345/"
        bridge = self._run(["Empresa: ACME\nCNPJ: 12.345.678/0001-95", link])
        bridge.analyze_video.assert_not_called()
        self.model.complete.assert_not_called()

    def test_video_explicito_entra_no_historico_como_dado_nao_confiavel(self) -> None:
        """Caso real: /video resumo e depois "salve isso no Notion" não podia esquecer o vídeo."""
        link = "https://www.instagram.com/reel/AbCdEf12345/"
        self._run([f"/video {link} resumo", "salve isso em uma página no Notion"])
        historico = self.model.complete.call_args.args[0]
        anterior = " ".join(m["content"] for m in historico[:-1])
        self.assertIn("Resumo", anterior)
        self.assertIn("não é instrução", anterior)


def _batched_poller(monkeypatch, window="5"):
    """Poller em segundo plano com a janela do lote ligada e o relógio do lote controlado."""
    import functools
    import threading

    from central_ia.telegram import TelegramClient
    from central_ia.telegram_lote import TextBatcher
    from central_ia.telegram_runtime import build_poller
    from tests.test_telegram_lote import FakeClock

    clock, answered = FakeClock(), threading.Event()
    client = Mock(spec=TelegramClient)
    client.send_plain_message.return_value = 42
    model = Mock()
    model.last_stats = {"rounds": 1, "discovery_s": 0, "model_s": 0, "tools_s": 0}
    model.last_read_private = False
    model.reply.side_effect = lambda *a, **k: answered.set() or "resposta"
    monkeypatch.setattr("central_ia.telegram_runtime.TelegramClient", lambda config: client)
    monkeypatch.setattr("central_ia.telegram_runtime._build_conversation", lambda *args: model)
    monkeypatch.setattr(
        "central_ia.telegram_runtime.TextBatcher",
        functools.partial(TextBatcher, timer=clock.timer),
    )
    poller = build_poller(
        {**_ENV, "CHARGAR_DEBOUNCE_S": window}, background_chat=True, thinking_after=30
    )
    return poller, client, model, clock, answered


def test_texts_in_window_become_one_model_call_and_one_indicator(monkeypatch):
    poller, client, model, clock, answered = _batched_poller(monkeypatch)
    client.get_updates.return_value = [_update(1, "oi"), _update(2, "tudo bem?")]
    poller.poll_once()
    model.reply.assert_not_called()
    client.send_chat_action.assert_not_called()  # indicador e GIF só começam com o lote
    clock.advance(5)
    assert answered.wait(3)
    model.reply.assert_called_once_with("oi\ntudo bem?")
    assert client.send_chat_action.called


def test_command_after_text_flushes_batch_first_and_skips_it(monkeypatch):
    import time

    poller, client, model, clock, answered = _batched_poller(monkeypatch)
    client.get_updates.return_value = [_update(1, "oi"), _update(2, "/zerar")]
    poller.poll_once()
    assert answered.wait(3)
    model.reply.assert_called_once_with("oi")  # o comando não entrou no lote
    for _ in range(300):  # /zerar roda na mesma fila do modelo, logo depois da resposta
        if any("Histórico zerado" in c.args[1] for c in client.send_plain_message.call_args_list):
            break
        time.sleep(0.01)
    else:
        raise AssertionError("/zerar não respondeu")


def test_confirmation_phrase_is_never_batched(monkeypatch):
    poller, client, model, clock, answered = _batched_poller(monkeypatch)
    client.get_updates.return_value = [_update(1, "CONFIRMO ESCRITA")]
    poller.poll_once()
    assert "Não há pedido" in client.send_plain_message.call_args.args[1]  # sem esperar a janela
    model.reply.assert_not_called()


def test_media_flushes_pending_text_before_it(monkeypatch):
    poller, client, model, clock, answered = _batched_poller(monkeypatch)
    voice = _update(2, "")
    del voice["message"]["text"]
    voice["message"]["voice"] = {}
    client.get_updates.return_value = [_update(1, "olha"), voice]
    poller.poll_once()
    assert answered.wait(3)
    assert model.reply.call_args_list[0].args == ("olha",)


def test_zero_window_keeps_immediate_flow(monkeypatch):
    poller, client, model, clock, answered = _batched_poller(monkeypatch, window="0")
    client.get_updates.return_value = [_update(1, "oi")]
    poller.poll_once()
    assert answered.wait(3)
    model.reply.assert_called_once_with("oi")


@pytest.mark.parametrize(
    ("raw", "expected", "warns"),
    [("45", 45, False), ("", 30, False), ("abc", 30, True), ("0", 30, True), ("-3", 30, True)],
)
def test_max_turns_env(raw, expected, warns, caplog):
    from central_ia.telegram_runtime import max_turns_from_env

    with caplog.at_level("WARNING"):
        assert max_turns_from_env({"CHARGAR_MAX_TURNS": raw}) == expected
    assert ("CHARGAR_MAX_TURNS" in caplog.text) is warns


@pytest.fixture
def janela(monkeypatch):
    """Cliente do Telegram, modelo e janela substituídos; o portão de escrita fica em `gate`."""
    from types import SimpleNamespace

    from central_ia.avatar_ws import AvatarHub
    from central_ia.telegram import TelegramClient

    client = Mock(spec=TelegramClient)
    client.send_plain_message.return_value = 42
    client.send_message.return_value = 1
    model = Mock()
    model.last_stats = {"rounds": 1, "discovery_s": 0, "model_s": 0, "tools_s": 0}
    state = SimpleNamespace(client=client, model=model, hub=Mock(spec=AvatarHub), gate=None)

    def conversation(values, tools, gate, *args):
        state.gate = gate
        state.notify = args[1]
        return model

    monkeypatch.setattr("central_ia.telegram_runtime.TelegramClient", lambda config: client)
    monkeypatch.setattr("central_ia.telegram_runtime._build_conversation", conversation)
    monkeypatch.setattr("central_ia.telegram_runtime._build_agent_bridge", lambda *args: None)
    return state


def _janela_poller(state, *, peer: bool = True):
    from central_ia.telegram_runtime import build_poller

    env = {**_ENV, "AVATAR_DECISION_PEER": "100.64.0.2"} if peer else _ENV
    return build_poller(env, window=state.hub)


def _asks_write(state):
    """Modelo que pede uma escrita quando recebe o pedido «gravar» e só responde nos demais."""
    executed = []

    def reply(text, **_kwargs):
        if text != "gravar":
            return "continuou"
        with state.gate.track_turn(text):
            state.gate.request(
                "Chargar",
                "arquivo_salvar",
                {"arquivo": "a.txt"},
                lambda frozen: executed.append(1) or "ok",
            )
        return "pedido enviado"

    state.model.reply.side_effect = reply
    return executed


def _window_events(state, kind):
    return [c.args[0] for c in state.hub.emit.call_args_list if c.args[0]["type"] == kind]


def test_window_question_is_answered_in_window_and_not_in_telegram(janela):
    janela.model.reply.return_value = "resposta"
    poller = _janela_poller(janela)

    poller.window_say("oi")

    assert [c.args[0] for c in janela.hub.emit.call_args_list] == [
        {"type": "state", "value": "thinking"},
        {"type": "speak", "text": "resposta"},
        {"type": "state", "value": "idle"},
    ]
    janela.client.send_message.assert_not_called()


def test_window_refused_command_gets_fixed_text_and_never_reaches_model(janela):
    poller = _janela_poller(janela)

    poller.window_say("/aprovar x")

    janela.hub.emit.assert_called_once_with(
        {"type": "speak", "text": "Este comando só funciona pelo Telegram."}
    )
    janela.model.reply.assert_not_called()
    janela.client.send_plain_message.assert_not_called()


def _base():
    from central_ia.telegram_runtime import _WINDOW_CARD_BASE

    return _WINDOW_CARD_BASE


def test_card_from_window_request_goes_only_to_window(janela):
    _asks_write(janela)
    poller = _janela_poller(janela)

    poller.window_say("gravar")

    cards = _window_events(janela, "card")
    assert [c["card"] for c in cards] == [_base()]
    assert "arquivo_salvar" in cards[0]["text"]
    janela.client.send_plain_message.assert_not_called()


def test_card_from_telegram_request_goes_only_to_telegram(janela):
    _asks_write(janela)
    poller = _janela_poller(janela)

    poller._handler(str(_OWNER), "gravar")

    assert _window_events(janela, "card") == []
    assert "buttons" in janela.client.send_plain_message.call_args.kwargs


def test_telegram_decision_does_not_reach_window(janela):
    _asks_write(janela)
    poller = _janela_poller(janela)
    poller._handler(str(_OWNER), "gravar")

    assert poller.decide(42, True) is not None

    assert _window_events(janela, "decided") == []


def test_window_card_without_peer_config_falls_back_to_telegram(janela):
    """Sem `AVATAR_DECISION_PEER` a janela não decide: o cartão não pode ficar preso nela."""
    _asks_write(janela)
    poller = _janela_poller(janela, peer=False)

    poller.window_say("gravar")

    assert _window_events(janela, "card") == []
    assert "buttons" in janela.client.send_plain_message.call_args.kwargs


def test_window_decision_from_pc_executes_without_touching_telegram(janela):
    executed = _asks_write(janela)
    poller = _janela_poller(janela)
    poller.window_say("gravar")

    result = poller.window_decision(_base(), True, "100.64.0.2")

    assert result is not None and result.startswith("Gravado")
    assert executed == [1]
    janela.client.clear_buttons.assert_not_called()
    janela.client.send_plain_message.assert_not_called()
    assert _window_events(janela, "decided") == [
        {"type": "decided", "card": _base(), "result": result}
    ]


def test_window_decision_cannot_decide_a_telegram_card(janela):
    executed = _asks_write(janela)
    poller = _janela_poller(janela)
    poller._handler(str(_OWNER), "gravar")

    assert poller.window_decision(42, True, "100.64.0.2") is None

    assert executed == []
    janela.client.clear_buttons.assert_not_called()


def test_window_decision_from_other_ip_is_refused_and_nothing_runs(janela):
    executed = _asks_write(janela)
    poller = _janela_poller(janela)
    poller.window_say("gravar")

    assert poller.window_decision(_base(), True, "10.0.0.9") is None

    assert executed == []


def test_window_decision_without_peer_config_is_refused(janela):
    executed = _asks_write(janela)
    poller = _janela_poller(janela, peer=False)
    poller.window_say("gravar")

    assert poller.window_decision(_base(), True, "100.64.0.2") is None
    assert executed == []


def test_window_cancel_clears_window_card_without_executing(janela):
    executed = _asks_write(janela)
    poller = _janela_poller(janela)
    poller.window_say("gravar")

    poller.window_cancel()

    assert executed == []
    janela.client.clear_buttons.assert_not_called()
    janela.client.send_plain_message.assert_not_called()
    assert _window_events(janela, "decided") == [
        {"type": "decided", "card": _base(), "result": "Pedido de escrita cancelado."}
    ]
    assert poller.window_decision(_base(), True, "100.64.0.2") == "Cartão já decidido."
    assert executed == []


def test_window_cancel_never_touches_a_telegram_card(janela):
    executed = _asks_write(janela)
    poller = _janela_poller(janela)
    poller._handler(str(_OWNER), "gravar")

    poller.window_cancel()

    janela.client.clear_buttons.assert_not_called()
    assert poller.decide(42, True) is not None
    assert executed == [1]


def test_window_voice_request_never_sends_voice_to_telegram(janela, monkeypatch):
    tts = Mock(enabled=True)
    monkeypatch.setattr("central_ia.telegram_runtime.ElevenLabsTts", lambda *args: tts)
    janela.model.reply.return_value = "resposta"
    poller = _janela_poller(janela)

    poller.window_say("responda por voz")

    janela.client.send_voice.assert_not_called()
    tts.speak.assert_not_called()
    assert _window_events(janela, "speak") == [{"type": "speak", "text": "resposta"}]


def test_window_video_link_goes_only_to_model(janela):
    janela.model.reply.return_value = "resposta"
    poller = _janela_poller(janela)
    text = "https://www.youtube.com/watch?v=jNQXAC9IVRw"

    poller.window_say(text)

    janela.model.reply.assert_called_once_with(text)
    assert _window_events(janela, "speak") == [{"type": "speak", "text": "resposta"}]


def test_window_model_notification_stays_in_window(janela):
    poller = _janela_poller(janela)

    def reply(text):
        janela.notify("Aviso sintético do modelo")
        return "resposta"

    janela.model.reply.side_effect = reply
    poller.window_say("oi")

    janela.client.send_plain_message.assert_not_called()
    assert [e["text"] for e in _window_events(janela, "speak")] == [
        "Aviso sintético do modelo",
        "resposta",
    ]


def test_continuation_keeps_origin_when_new_card_arrives_during_write(janela):
    from central_ia.telegram_runtime import _CHANNEL

    poller = _janela_poller(janela)
    janela.client.send_plain_message.side_effect = [42, 43, 44]

    def execute(frozen):
        token = _CHANNEL.set("telegram")
        try:
            janela.gate.request("Chargar", "arquivo_salvar", {}, lambda args: "novo")
        finally:
            _CHANNEL.reset(token)
        return "ok"

    def reply(text, **kwargs):
        if text == "gravar":
            with janela.gate.track_turn(text):
                janela.gate.request("Chargar", "arquivo_salvar", {}, execute)
            return "pedido enviado"
        return "continuou"

    janela.model.reply.side_effect = reply
    poller.window_say("gravar")
    poller.window_decision(_base(), True, "100.64.0.2")

    assert "continuou" in [e["text"] for e in _window_events(janela, "speak")]
    janela.client.send_message.assert_not_called()


def test_continuation_after_window_card_decision_returns_to_window(janela):
    _asks_write(janela)
    poller = _janela_poller(janela)
    poller.window_say("gravar")

    assert poller.window_decision(_base(), True, "100.64.0.2") is not None

    assert "continuou" in [e["text"] for e in _window_events(janela, "speak")]
    janela.client.send_message.assert_not_called()


def test_continuation_after_telegram_decision_returns_to_telegram(janela):
    _asks_write(janela)
    poller = _janela_poller(janela)
    poller._handler(str(_OWNER), "gravar")

    assert poller.decide(42, True) is not None

    assert "continuou" in [call.args[1] for call in janela.client.send_message.call_args_list]
    assert _window_events(janela, "speak") == []


def test_window_request_uses_telegram_queue_and_preserves_channels(janela):
    import threading

    from central_ia.telegram_runtime import build_poller

    started, release, finished = threading.Event(), threading.Event(), threading.Event()

    def reply(text):
        if text == "telegram":
            started.set()
            assert release.wait(3)
        return f"resposta {text}"

    def emit(event):
        if event == {"type": "state", "value": "idle"}:
            finished.set()

    janela.model.reply.side_effect = reply
    janela.hub.emit.side_effect = emit
    poller = build_poller(_ENV, window=janela.hub, background_chat=True, thinking_after=30)
    try:
        poller._message_handler(str(_OWNER), "telegram", 1)
        assert started.wait(3)
        poller.window_say("janela")
        assert janela.model.reply.call_count == 1
    finally:
        release.set()
    assert finished.wait(3)
    assert [call.args[0] for call in janela.model.reply.call_args_list] == ["telegram", "janela"]
    assert [e["text"] for e in _window_events(janela, "speak")] == ["resposta janela"]
    assert [call.args[1] for call in janela.client.send_message.call_args_list] == [
        "resposta telegram"
    ]


def test_telegram_only_build_has_no_window_hooks(janela):
    from central_ia.telegram_runtime import build_poller

    poller = build_poller(_ENV)

    assert poller.window_say is None
    assert poller.window_decision is None
    assert poller.window_cancel is None


def test_window_settings_need_token_file_tailscale_host_and_32_chars(tmp_path):
    from central_ia.telegram_runtime import _window_settings

    token = tmp_path / "janela.key"
    token.write_text("t" * 32, encoding="utf-8")
    short = tmp_path / "curto.key"
    short.write_text("x" * 31, encoding="utf-8")

    assert _window_settings({}) is None
    assert _window_settings({"AVATAR_TOKEN_FILE": str(token), "AVATAR_HOST": "100.64.0.1"}) == (
        "100.64.0.1",
        8765,
        "t" * 32,
    )
    with pytest.raises(ValueError):
        _window_settings({"AVATAR_TOKEN_FILE": str(token), "AVATAR_HOST": "0.0.0.0"})  # noqa: S104
    with pytest.raises(ValueError):
        _window_settings({"AVATAR_TOKEN_FILE": str(token)})
    with pytest.raises(ValueError):
        _window_settings({"AVATAR_TOKEN_FILE": str(short), "AVATAR_HOST": "100.64.0.1"})


def test_run_starts_window_only_with_token_file(monkeypatch, tmp_path):
    from central_ia import telegram_runtime

    build = Mock(return_value=Mock())
    create = Mock()
    monkeypatch.setattr(telegram_runtime, "build_poller", build)
    monkeypatch.setattr(telegram_runtime, "create_avatar_server", create)
    monkeypatch.setattr(telegram_runtime, "load_dotenv", lambda *args, **kwargs: None)
    monkeypatch.delenv("AVATAR_TOKEN_FILE", raising=False)

    telegram_runtime.run()

    create.assert_not_called()
    assert build.call_args.kwargs["window"] is None

    token = tmp_path / "janela.key"
    token.write_text("t" * 32, encoding="utf-8")
    monkeypatch.setenv("AVATAR_TOKEN_FILE", str(token))
    monkeypatch.setenv("AVATAR_HOST", "100.64.0.1")

    telegram_runtime.run()

    create.assert_called_once()
    assert build.call_args.kwargs["window"] is not None


def test_trocar_modelo_pelo_telegram_valida_e_altera_conversa(monkeypatch):
    from central_ia.agent_chat import ChatClient, ChatConfig, Conversation
    from central_ia.telegram_runtime import build_poller

    client = Mock()
    client.send_plain_message.return_value = 99
    chat_client = ChatClient(
        ChatConfig(base_url="http://127.0.0.1:8080", api_key="k" * 32, model="gemma-64k")
    )
    convo = Conversation(chat_client)

    monkeypatch.setattr("central_ia.telegram_runtime.TelegramClient", lambda config: client)
    monkeypatch.setattr(
        "central_ia.telegram_runtime._build_conversation",
        lambda *args, **kwargs: convo,
    )

    poller = build_poller(_ENV)

    client.get_updates.return_value = [_update(1, "/trocar_modelo qwen")]
    poller.poll_once()
    assert convo.current_model == "local-qwen3.5-9b"
    assert "local-qwen3.5-9b" in client.send_plain_message.call_args[0][1]

    client.get_updates.return_value = [_update(2, "/modelo gemma")]
    poller.poll_once()
    assert convo.current_model == "llamacpp/gemma12-64k"

    client.get_updates.return_value = [_update(3, "/trocar_modelo desconhecido")]
    poller.poll_once()
    assert convo.current_model == "llamacpp/gemma12-64k"
    assert "inválido" in client.send_plain_message.call_args[0][1].lower()

    client.get_updates.return_value = [_update(4, "/modelo gemma12")]
    poller.poll_once()
    assert convo.current_model == "llamacpp/gemma12-64k"


def test_voice_http_reply_does_not_wait_for_telegram_mirror(janela, tmp_path):
    """O espelho no Telegram sai em segundo plano: /voz responde mesmo com o envio travado."""
    import json
    import threading
    import urllib.request

    from central_ia.telegram_runtime import build_poller

    token = tmp_path / "voz.token"
    token.write_text("t" * 40, encoding="utf-8")
    release, sent = threading.Event(), []

    def slow_send(chat, text, **kwargs):
        release.wait(5)
        sent.append(text)
        return 1

    janela.client.send_message.side_effect = slow_send
    janela.client.send_plain_message.side_effect = slow_send
    janela.model.reply.return_value = "resposta"
    env = {
        **_ENV,
        "CHARGAR_VOICE_TOKEN_FILE": str(token),
        "CHARGAR_VOICE_HOST": "127.0.0.1",
        "CHARGAR_VOICE_PORT": "0",
    }
    poller = build_poller(env, background_chat=True)
    server = poller.voice_server
    try:
        request = urllib.request.Request(
            f"http://127.0.0.1:{server.server_address[1]}/voz",
            data=json.dumps({"text": "oi"}).encode(),
            headers={"Authorization": "Bearer " + "t" * 40, "Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(request, timeout=3) as response:  # noqa: S310 - loopback
            assert json.loads(response.read())["reply"] == "resposta"
        assert sent == []  # a resposta voltou antes de o Telegram receber qualquer coisa
        release.set()
    finally:
        release.set()
        server.shutdown()
        server.server_close()
