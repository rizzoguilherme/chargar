"""Gemini pessoal com configuração controlada e nenhuma ferramenta exposta."""

import json
import subprocess
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

from central_ia.cli_agents import CliAgent
from central_ia import gemini_transport
from central_ia.gemini_transport import GeminiRunner, preflight


class GeminiProcesses:
    def __init__(self, tools=0, version="0.64.0"):
        self.tools, self.version, self.calls = tools, version, []

    def __call__(self, command, cwd, **options):
        def invoke(actual, **kwargs):
            self.calls.append((actual, options))
            if "--version" in actual:
                return subprocess.CompletedProcess(actual, 0, self.version, "")
            settings = json.loads((cwd / ".gemini/settings.json").read_text())
            self.assert_settings = settings
            return subprocess.CompletedProcess(
                actual,
                0,
                json.dumps({"response": "OK", "stats": {"tools": {"totalCalls": self.tools}}}),
                "",
            )

        return invoke


class GeminiTransportTests(unittest.TestCase):
    def test_env_no_home_fora_dos_ancestrais_do_workspace_bloqueia_sem_leitura(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            user = root / "home/.gemini"
            user.mkdir(parents=True)
            (user / "settings.json").write_text(
                json.dumps({"security": {"auth": {"selectedType": "oauth-personal"}}})
            )
            (user.parent / ".env").mkdir()
            self.assertEqual(preflight(user, (), root / "work"), "user_configuration_unverified")

    def test_oauth_e_politica_negam_todas_ferramentas(self):
        fake = GeminiProcesses()
        with TemporaryDirectory() as folder:
            runner = GeminiRunner(
                ("node.exe", "gemini.js"),
                Path(folder),
                policy_check=lambda: None,
                process_factory=fake,
            )
            reply = CliAgent("gemini", runner.command, runner).invoke("Teste", 30)
            self.assertEqual(reply.content, "OK")
            arguments, _ = fake.calls[-1]
            self.assertIn("--policy", arguments)
            self.assertEqual(arguments[arguments.index("--extensions") + 1], "none")
            self.assertIn('toolName = "*"', (Path(folder) / "responses-only.toml").read_text())
            self.assertFalse(fake.assert_settings["hooksConfig"]["enabled"])
            self.assertFalse(fake.assert_settings["skills"]["enabled"])
            self.assertEqual(fake.assert_settings["mcp"]["allowed"], ["central-ia-no-mcp"])
            self.assertEqual(fake.assert_settings["tools"]["core"], [])

    def test_precondicao_ausente_nao_inicia_processo(self):
        for reason in (
            "login_required",
            "managed_policy_unverified",
            "user_configuration_unverified",
        ):
            fake = GeminiProcesses()
            with self.subTest(reason=reason), TemporaryDirectory() as folder:
                runner = GeminiRunner(
                    ("node.exe", "gemini.js"),
                    Path(folder),
                    policy_check=lambda reason=reason: reason,
                    process_factory=fake,
                )
                reply = CliAgent("gemini", runner.command, runner).invoke("Teste", 30)
                self.assertEqual(reply.error_code, reason)
                self.assertEqual(fake.calls, [])

    def test_ferramenta_observada_ou_versao_diferente_bloqueia(self):
        for tools, version, expected in (
            (1, "0.64.0", "permission_denied"),
            (0, "other", "unsupported_cli_version"),
        ):
            with self.subTest(expected=expected), TemporaryDirectory() as folder:
                runner = GeminiRunner(
                    ("node.exe", "gemini.js"),
                    Path(folder),
                    policy_check=lambda: None,
                    process_factory=GeminiProcesses(tools, version),
                )
                reply = CliAgent("gemini", runner.command, runner).invoke("Teste", 30)
                self.assertEqual(reply.error_code, expected)
                if tools:
                    self.assertEqual(reply.status, "permission_denied")

    def test_preflight_so_aceita_configuracao_pessoal_minima(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            # Os ancestrais do temporário incluem o HOME real; ignora o que está fora de root.
            real = gemini_transport._present
            patch = mock.patch.object(
                gemini_transport, "_present", lambda p: root in p.parents and real(p)
            )
            patch.start()
            self.addCleanup(patch.stop)
            user = root / "user"
            user.mkdir()
            settings = user / "settings.json"
            self.assertEqual(preflight(user, (root / "system",), root / "work"), "login_required")
            settings.write_text(
                json.dumps({"security": {"auth": {"selectedType": "oauth-personal"}}})
            )
            self.assertIsNone(preflight(user, (root / "system",), root / "work"))
            (root / "system").mkdir()
            self.assertEqual(
                preflight(user, (root / "system",), root / "work"), "managed_policy_unverified"
            )
            settings.write_text(json.dumps({"mcpServers": {"synthetic": {}}}))
            self.assertEqual(preflight(user, (), root / "work"), "user_configuration_unverified")
