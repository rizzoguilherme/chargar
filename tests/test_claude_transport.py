"""Autorização de uso restrito do Claude, sem modelo ou credenciais nos testes."""

import json
import subprocess
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from central_ia.claude_transport import ClaudeRunner
from central_ia.cli_agents import CliAgent


class FakeProcesses:
    def __init__(self, auth=None, version="2.1.300 (Claude Code)"):
        self.auth = (
            auth
            if auth is not None
            else {
                "loggedIn": True,
                "authMethod": "claude.ai",
                "apiProvider": "firstParty",
                "subscriptionType": "pro",
            }
        )
        self.version, self.calls = version, []

    def __call__(self, command, cwd):
        def invoke(actual, *, input, timeout, shell):
            self.calls.append(actual)
            if "--version" in actual:
                output = self.version
            elif "auth" in actual:
                output = json.dumps(self.auth)
            else:
                output = '{"type":"result","is_error":false,"result":"OK"}'
            return subprocess.CompletedProcess(actual, 0, output, "")

        return invoke


class ClaudeTransportTests(unittest.TestCase):
    def test_politica_gerenciada_bloqueia_antes_de_lancar_qualquer_processo(self):
        fake = FakeProcesses()
        with TemporaryDirectory() as folder:
            runner = ClaudeRunner(
                ("claude.exe",), Path(folder), policy_check=lambda: True, process_factory=fake
            )
            reply = CliAgent("claude", ("claude.exe",), runner).invoke("Teste", 30)
        self.assertEqual(reply.status, "unavailable")
        self.assertEqual(reply.error_code, "managed_policy_unverified")
        self.assertEqual(fake.calls, [])

    def test_auth_ausente_empresa_ou_api_nao_lanca_modelo(self):
        for change in [
            {"loggedIn": False},
            {"subscriptionType": "enterprise"},
            {"authMethod": "apiKey"},
            {"apiProvider": "bedrock"},
        ]:
            fake = FakeProcesses()
            fake.auth.update(change)
            with self.subTest(change=change), TemporaryDirectory() as folder:
                runner = ClaudeRunner(
                    ("claude.exe",), Path(folder), policy_check=lambda: False, process_factory=fake
                )
                reply = CliAgent("claude", ("claude.exe",), runner).invoke("Teste", 30)
                self.assertEqual(reply.status, "unavailable")
                self.assertFalse(any("--print" in command for command in fake.calls))

    def test_assinatura_pessoal_permite_somente_argv_restrito(self):
        fake = FakeProcesses()
        with TemporaryDirectory() as folder:
            runner = ClaudeRunner(
                ("claude.exe",), Path(folder), policy_check=lambda: False, process_factory=fake
            )
            agent = CliAgent("claude", ("claude.exe",), runner)
            reply = agent.invoke("Teste", 30)
        self.assertEqual(reply.content, "OK")
        command = fake.calls[-1]
        self.assertIn("--safe-mode", command)
        self.assertEqual(command[command.index("--tools") + 1], "")
        self.assertIn("--strict-mcp-config", command)
        settings = json.loads(command[command.index("--settings") + 1])
        self.assertTrue(settings["disableAllHooks"])

    def test_versao_nova_exige_nova_validacao(self):
        fake = FakeProcesses(version="99.0.0 (Claude Code)")
        with TemporaryDirectory() as folder:
            runner = ClaudeRunner(
                ("claude.exe",), Path(folder), policy_check=lambda: False, process_factory=fake
            )
            reply = CliAgent("claude", ("claude.exe",), runner).invoke("Teste", 30)
        self.assertEqual(reply.error_code, "unsupported_cli_version")
