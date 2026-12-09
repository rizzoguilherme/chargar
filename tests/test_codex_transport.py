"""Modo resposta do Codex, com configuração isolada e login oficial ChatGPT."""

import json
import subprocess
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from central_ia.cli_agents import CliAgent
from central_ia.codex_transport import CodexRunner


class CodexProcesses:
    def __init__(self, auth="Logged in using ChatGPT"):
        self.auth, self.calls = auth, []

    def __call__(self, command, cwd, **options):
        def invoke(actual, **kwargs):
            self.calls.append(actual)
            if "--version" in actual:
                return subprocess.CompletedProcess(actual, 0, "codex-cli 0.162.1", "")
            if "login" in actual:
                return subprocess.CompletedProcess(actual, 0, "", self.auth)
            events = [
                {"type": "item.completed", "item": {"type": "agent_message", "text": "OK"}},
                {"type": "turn.completed", "usage": {}},
            ]
            return subprocess.CompletedProcess(
                actual, 0, "\n".join(json.dumps(e) for e in events), ""
            )

        return invoke


class CodexTransportTests(unittest.TestCase):
    def test_login_chatgpt_e_ferramentas_desabilitadas(self):
        fake = CodexProcesses()
        with TemporaryDirectory() as folder:
            runner = CodexRunner(
                ("codex.exe",), Path(folder), policy_check=lambda: False, process_factory=fake
            )
            reply = CliAgent("codex", ("codex.exe",), runner).invoke("Teste", 30)
        self.assertEqual(reply.content, "OK")
        arguments = fake.calls[-1]
        disabled = {arguments[i + 1] for i, arg in enumerate(arguments) if arg == "--disable"}
        self.assertTrue(
            {
                "hooks",
                "shell_tool",
                "plugins",
                "apps",
                "browser_use",
                "multi_agent",
                "view_image",
                "code_mode_host",
            }
            <= disabled
        )
        self.assertIn("--ignore-user-config", arguments)
        self.assertEqual(arguments[arguments.index("--sandbox") + 1], "read-only")

    def test_chave_api_ou_politica_nao_habilitam_modelo(self):
        for policy, auth in [
            (True, "Logged in using ChatGPT"),
            (False, "Logged in using an API key"),
        ]:
            fake = CodexProcesses(auth)
            with self.subTest(policy=policy), TemporaryDirectory() as folder:
                runner = CodexRunner(
                    ("codex.exe",),
                    Path(folder),
                    policy_check=lambda policy=policy: policy,
                    process_factory=fake,
                )
                reply = CliAgent("codex", ("codex.exe",), runner).invoke("Teste", 30)
                self.assertEqual(reply.status, "unavailable")
                self.assertFalse(any("exec" in args for args in fake.calls))
