"""Testes do reinício da e2 com confirmação: o modelo só pede; o operador confirma pelo Telegram."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from central_ia.e2_restart import RestartGate


class _Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


def _gate(clock=None, restart=None):
    restart = restart if restart is not None else Mock(return_value="active")
    notify = Mock()
    gate = RestartGate(restart, clock=clock or _Clock())
    gate.bind(notify)
    return gate, restart, notify


class RestartGateTests(unittest.TestCase):
    def test_request_notifies_the_operator_and_never_restarts(self):
        gate, restart, notify = _gate()

        answer = gate.request({})

        notify.assert_called_once()
        self.assertIn("REINICIAR", notify.call_args.args[0])
        self.assertIn("Nada foi reiniciado", answer)
        restart.assert_not_called()

    def test_model_cannot_confirm_by_repeating_the_request(self):
        gate, restart, _ = _gate()
        for _ in range(5):
            gate.request({})

        restart.assert_not_called()

    def test_only_one_pending_request_at_a_time(self):
        gate, _, notify = _gate()
        gate.request({})

        self.assertIn("Já existe", gate.request({}))
        notify.assert_called_once()

    def test_confirmation_restarts_once_and_reports(self):
        gate, restart, _ = _gate()
        gate.request({})

        first = gate.handle_reply(" reiniciar ")
        second = gate.handle_reply("REINICIAR")

        restart.assert_called_once()
        self.assertIn("active", first)
        self.assertIn("Não há pedido", second)

    def test_cancel_clears_the_request_without_restarting(self):
        gate, restart, _ = _gate()
        gate.request({})

        self.assertIn("cancelado", gate.handle_reply("CANCELAR"))
        self.assertIn("Não há pedido", gate.handle_reply("REINICIAR"))
        restart.assert_not_called()

    def test_confirmation_without_request_does_nothing(self):
        gate, restart, _ = _gate()

        self.assertIn("Não há pedido", gate.handle_reply("REINICIAR"))
        restart.assert_not_called()

    def test_request_expires(self):
        clock = _Clock()
        gate, restart, _ = _gate(clock)
        gate.request({})
        clock.now += 301

        self.assertIn("Não há pedido", gate.handle_reply("REINICIAR"))
        restart.assert_not_called()

    def test_cooldown_after_a_restart(self):
        clock = _Clock()
        gate, _, notify = _gate(clock)
        gate.request({})
        gate.handle_reply("REINICIAR")

        self.assertIn("há pouco", gate.request({}))
        clock.now += 121
        gate.request({})
        self.assertEqual(notify.call_count, 2)

    def test_other_texts_are_not_handled(self):
        gate, _, _ = _gate()

        for text in ("oi", "reiniciar agora", "REINICIAR!", "", "reinicia"):
            self.assertIsNone(gate.handle_reply(text), text)

    def test_operator_phrase_opens_the_request_without_the_model(self):
        gate, restart, notify = _gate()

        answer = gate.handle_reply("  Reinicie o trabalhador da e2 ")

        self.assertEqual(answer, "Pedido registrado.")
        notify.assert_called_once()
        restart.assert_not_called()
        self.assertIn("active", gate.handle_reply("REINICIAR"))
        restart.assert_called_once()

    def test_operator_phrase_respects_cooldown_and_single_pending(self):
        gate, _, notify = _gate()

        gate.handle_reply("reiniciar e2")
        again = gate.handle_reply("reiniciar e2")

        self.assertIn("Já existe", again)
        self.assertEqual(notify.call_count, 1)

    def test_phrase_variants_open_the_request(self):
        for text in (
            "Reinicie o trabalhador da e2, por favor.",
            "reiniciar e2!",
            "Reinicie a e2",
            "reinicio o trabalhador da e2",
            "use a ferramenta e2_reiniciar para pedir o reinício do trabalhador da e2",
            "Chame e2_reiniciar",
        ):
            gate, _, notify = _gate()
            self.assertEqual(gate.handle_reply(text), "Pedido registrado.", text)
            notify.assert_called_once()

    def test_mentioning_the_tool_without_a_command_does_not_open_a_request(self):
        for text in ("o que é e2_reiniciar?", "e2_reiniciar", "reiniciar o PC", "reinicie tudo"):
            gate, _, notify = _gate()
            self.assertIsNone(gate.handle_reply(text), text)
            notify.assert_not_called()

    def test_unbound_gate_refuses(self):
        gate = RestartGate(Mock(), clock=_Clock())

        self.assertIn("indisponível", gate.request({}))

    def test_failed_notification_leaves_no_pending_request(self):
        gate, restart, notify = _gate()
        notify.side_effect = RuntimeError("rede")

        self.assertIn("Não consegui avisar", gate.request({}))
        self.assertIn("Não há pedido", gate.handle_reply("REINICIAR"))
        restart.assert_not_called()


class HybridLocalToolTests(unittest.TestCase):
    def _hybrid(self, local):
        from central_ia.code_mode import HybridTools, ServerCatalog

        return HybridTools(ServerCatalog([]), local_tools=local)

    def test_local_tool_is_listed_and_runs(self):
        gate, restart, notify = _gate()
        tools = self._hybrid(gate.local_tools())

        names = [d["function"]["name"] for d in tools.definitions()]
        answer = tools.run("e2_reiniciar", "{}")

        self.assertIn("e2_reiniciar", names)
        self.assertIn("Pedido enviado", answer)
        notify.assert_called_once()
        restart.assert_not_called()

    def test_failing_local_tool_becomes_text(self):
        def boom(arguments):
            raise RuntimeError("segredo-interno")

        tools = self._hybrid({"x": ("d", {"type": "object", "properties": {}}, boom)})

        with self.assertLogs("central_ia.code_mode", level="WARNING"):
            answer = tools.run("x", "{}")

        self.assertEqual(answer, "Erro ao executar a ferramenta.")


class TelegramFlowTests(unittest.TestCase):
    """Do poller: o pedido do modelo vira aviso ao operador, e REINICIAR/CANCELAR pulam o modelo."""

    def setUp(self):
        from central_ia.telegram import TelegramClient

        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        key = Path(directory.name) / "chave"
        key.write_text("x", encoding="utf-8")
        self.env = {
            "TELEGRAM_BOT_TOKEN": "123456:" + "A" * 35,
            "TELEGRAM_OWNER_ID": "42",
            "E2_OPS_HOST": "ubuntu@10.0.0.9",
            "E2_OPS_KEY": str(key),
            "GRU_OUTPUT_DIR": str(Path(directory.name) / "out"),
        }
        self.client = Mock(spec=TelegramClient)
        self.client.send_message.return_value = 1
        patcher = patch(
            "central_ia.telegram_runtime.TelegramClient", Mock(return_value=self.client)
        )
        patcher.start()
        self.addCleanup(patcher.stop)

    def _poll(self, poller, update_id, text):
        self.client.get_updates.return_value = [
            {
                "update_id": update_id,
                "message": {
                    "message_id": update_id,
                    "from": {"id": 42, "is_bot": False},
                    "chat": {"id": 42, "type": "private"},
                    "text": text,
                },
            }
        ]
        poller.poll_once()

    def _sent(self):
        return [
            call.args[1]
            for call in self.client.method_calls
            if call[0] in ("send_message", "send_plain_message")
        ]

    def _poller_with(self, gate):
        from central_ia.telegram_runtime import build_poller

        with patch("central_ia.telegram_runtime._build_restart_gate", return_value=gate):
            return build_poller(self.env)

    def test_model_request_then_operator_confirmation_restarts_once(self):
        restart = Mock(return_value="active")
        gate = RestartGate(restart)
        poller = self._poller_with(gate)

        gate.request({})  # o modelo pede: o código avisa o operador pelo bot
        self.assertIn("REINICIAR", self._sent()[-1])
        restart.assert_not_called()
        self._poll(poller, 1, "REINICIAR")

        restart.assert_called_once()
        self.assertIn("active", self._sent()[-1])

    def test_cancel_and_unrequested_confirmation_do_not_restart(self):
        restart = Mock(return_value="active")
        gate = RestartGate(restart)
        poller = self._poller_with(gate)

        self._poll(poller, 1, "REINICIAR")
        gate.request({})
        self._poll(poller, 2, "CANCELAR")
        self._poll(poller, 3, "REINICIAR")

        restart.assert_not_called()
        self.assertIn("cancelado", self._sent()[-2])

    def test_gate_is_off_without_host_or_with_bad_key(self):
        from central_ia.telegram_runtime import _build_restart_gate

        self.assertIsNone(_build_restart_gate({}))
        with self.assertLogs("central_ia.telegram_runtime", level="WARNING"):
            self.assertIsNone(
                _build_restart_gate({"E2_OPS_HOST": "ubuntu@h", "E2_OPS_KEY": "/nao/existe"})
            )

    def test_tool_description_tells_the_model_it_only_asks(self):
        gate, _, _ = _gate()

        description = gate.local_tools()["e2_reiniciar"][0]
        self.assertIn("depois que o operador confirmar", description)
        self.assertEqual(
            gate.local_tools()["e2_reiniciar"][1], {"type": "object", "properties": {}}
        )


if __name__ == "__main__":
    unittest.main()
