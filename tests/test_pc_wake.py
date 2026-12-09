"""Testes do /ligar: Wake-on-LAN pelo tablet, comando fixo por SSH e aviso de PC pronto."""

import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

from central_ia.pc_wake import PcWake, wake_from_environment

_HOST = "u0_a123@10.0.0.7"


class _Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


class _Runner:
    def __init__(self, returncode=0, error=None):
        self.calls = []
        self._returncode = returncode
        self._error = error

    def __call__(self, command, **kwargs):
        self.calls.append((command, kwargs))
        if self._error:
            raise self._error
        return subprocess.CompletedProcess(command, self._returncode, "", "")


class PcWakeTests(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._dir.cleanup)
        self.key = Path(self._dir.name) / "chave"
        self.key.write_text("x", encoding="utf-8")

    def _wake(self, runner=None, clock=None, online=lambda: False):
        self.runner = runner or _Runner()
        self.clock = clock or _Clock()
        self.notify = Mock()
        self.started = []
        wake = PcWake(
            _HOST,
            self.key,
            port=8022,
            is_online=online,
            run=self.runner,
            clock=self.clock,
            sleep=lambda _s: None,
            start=self.started.append,
        )
        wake.bind(self.notify)
        return wake

    def test_request_runs_one_fixed_command_without_shell(self):
        wake = self._wake()

        answer = wake.request({"x": "; rm -rf /"})

        command, kwargs = self.runner.calls[0]
        self.assertEqual(command[-2:], [_HOST, "wake"])
        self.assertIn("-p", command)
        self.assertEqual(command[command.index("-p") + 1], "8022")
        self.assertIn("BatchMode=yes", command)
        self.assertFalse(kwargs.get("shell", False))
        self.assertNotIn("rm -rf", " ".join(command))
        self.assertIn("enviado", answer)

    def test_cooldown_blocks_a_second_request(self):
        wake = self._wake()
        wake.request({})

        self.assertIn("há pouco", wake.request({}))
        self.assertEqual(len(self.runner.calls), 1)

        self.clock.now += 121
        wake.request({})
        self.assertEqual(len(self.runner.calls), 2)

    def test_ssh_failures_become_short_text_and_do_not_start_the_watch(self):
        for runner in (
            _Runner(returncode=255),
            _Runner(error=subprocess.TimeoutExpired("ssh", 20)),
            _Runner(error=FileNotFoundError()),
        ):
            wake = self._wake(runner)
            answer = wake.request({})
            self.assertIn("tablet", answer)
            self.assertEqual(self.started, [])

    def test_failure_does_not_burn_the_cooldown(self):
        wake = self._wake(_Runner(returncode=255))
        wake.request({})

        self.assertNotIn("há pouco", wake.request({}))

    def test_watch_notifies_when_the_pc_answers(self):
        answers = iter([False, False, False, True])  # 1ª: checagem antes de ligar
        wake = self._wake(online=lambda: next(answers))
        wake.request({})

        self.started[0]()

        self.notify.assert_called_once()
        self.assertIn("online", self.notify.call_args.args[0])

    def test_watch_gives_up_with_a_message(self):
        wake = self._wake(online=lambda: False)
        wake.request({})

        self.started[0]()

        self.assertIn("não respondeu", self.notify.call_args.args[0])

    def test_already_online_skips_the_wake(self):
        wake = self._wake(online=lambda: True)

        answer = wake.request({})

        self.assertIn("já está online", answer)
        self.assertEqual(self.runner.calls, [])

    def test_phrases_open_the_request_and_other_text_goes_to_the_model(self):
        wake = self._wake()

        for phrase in ("/ligar", " Ligar PC ", "liga o pc", "ligar o pc"):
            self.clock.now += 200
            self.assertIsNotNone(wake.handle_reply(phrase), phrase)
        self.assertIsNone(wake.handle_reply("liga o pc e roda o benchmark"))
        self.assertIsNone(wake.handle_reply("oi"))

    def test_local_tool_is_registered_without_arguments(self):
        tool = self._wake().local_tools()["pc_ligar"]

        self.assertEqual(tool[1], {"type": "object", "properties": {}})

    def test_unbound_wake_does_nothing(self):
        wake = PcWake(_HOST, self.key, run=_Runner())

        self.assertIn("indisponível", wake.request({}))

    def test_rejects_bad_host_port_and_missing_key(self):
        for host in ("u0", "u0@h; id", "-oProxyCommand=x@h", "a b@c", ""):
            with self.assertRaises(ValueError, msg=host):
                PcWake(host, self.key)
        with self.assertRaises(ValueError):
            PcWake(_HOST, self.key, port=0)
        with self.assertRaises(ValueError):
            PcWake(_HOST, Path(self._dir.name) / "nao-existe")

    def test_from_environment(self):
        self.assertIsNone(wake_from_environment({}))
        env = {
            "WAKE_HOST": _HOST,
            "WAKE_KEY": str(self.key),
            "WAKE_PORT": "8022",
            "PC_CHECK_ADDR": "10.0.0.1:8700",
        }
        self.assertIsNotNone(wake_from_environment(env))
        with self.assertRaises(ValueError):
            wake_from_environment({**env, "PC_CHECK_ADDR": "sem-porta"})

    def test_runtime_turns_bad_configuration_into_no_wake(self):
        from central_ia.telegram_runtime import _build_wake

        self.assertIsNone(_build_wake({}))
        self.assertIsNone(_build_wake({"WAKE_HOST": _HOST, "WAKE_KEY": "/nao/existe"}))


if __name__ == "__main__":
    unittest.main()
