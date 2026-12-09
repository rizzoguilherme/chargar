"""Saídas oficiais normalizadas sem inferir cotas de falhas genéricas."""

import json
import subprocess
import unittest

from central_ia.cli_agents import CliAgent, discover_commands


class FakeRunner:
    def __init__(self, stdout="", returncode=0, error=None):
        self.stdout, self.returncode, self.error = stdout, returncode, error
        self.received = None

    def __call__(self, args, **kwargs):
        self.received = (args, kwargs)
        if self.error:
            raise self.error
        return subprocess.CompletedProcess(args, self.returncode, self.stdout, "não persistir")


class CliTests(unittest.TestCase):
    def test_claude_json_e_prompt_via_stdin(self):
        runner = FakeRunner(
            json.dumps(
                {
                    "type": "result",
                    "subtype": "success",
                    "is_error": False,
                    "result": '{"approved":true,"findings":[]}',
                    "session_id": "synthetic",
                }
            )
        )
        agent = CliAgent("claude", ("claude.exe",), runner)
        prompt = "Revisar conteúdo sintético; $(comando)"
        reply = agent.invoke(prompt, 30.0)
        self.assertEqual(reply.status, "available")
        self.assertIn('"approved":true', reply.content)
        args, kwargs = runner.received
        self.assertNotIn(prompt, args)
        self.assertEqual(kwargs["input"], prompt)
        self.assertFalse(kwargs["shell"])
        self.assertIn("--safe-mode", args)
        self.assertIn("--tools", args)
        self.assertIn("", args)

    def test_codex_jsonl_exige_turno_completo(self):
        events = [
            {"type": "thread.started", "thread_id": "synthetic"},
            {"type": "item.completed", "item": {"type": "agent_message", "text": "OK"}},
            {"type": "turn.completed", "usage": {}},
        ]
        runner = FakeRunner("\n".join(json.dumps(item) for item in events))
        self.assertEqual(
            CliAgent("codex", ("codex.exe",), runner).invoke("Teste", 30).content, "OK"
        )
        runner.stdout = "\n".join(json.dumps(item) for item in events[:-1])
        self.assertEqual(
            CliAgent("codex", ("codex.exe",), runner).invoke("Teste", 30).status, "unknown"
        )

    def test_codex_usage_limit_real_vira_limited(self):
        message = "You've hit your usage limit. Try again later."
        events = [
            {"type": "thread.started", "thread_id": "synthetic"},
            {"type": "turn.started"},
            {"type": "error", "message": message},
            {"type": "turn.failed", "error": {"message": message}},
        ]
        runner = FakeRunner("\n".join(json.dumps(item) for item in events), 1)
        reply = CliAgent("codex", ("codex.exe",), runner).invoke("Teste", 30)
        self.assertEqual((reply.status, reply.error_code), ("limited", "usage_limit"))
        self.assertIsNone(reply.content)
        events[-1]["error"]["message"] = "falha qualquer"
        runner.stdout = "\n".join(json.dumps(item) for item in events)
        self.assertEqual(
            CliAgent("codex", ("codex.exe",), runner).invoke("Teste", 30).status, "unknown"
        )

    def test_gemini_json(self):
        runner = FakeRunner('{"session_id":"synthetic","response":"OK","stats":{}}')
        self.assertEqual(
            CliAgent("gemini", ("node.exe", "gemini.js"), runner).invoke("Teste", 30).content, "OK"
        )

    def test_gemini_workspace_nao_confiavel_nao_vira_indisponibilidade(self):
        runner = FakeRunner("", 55)
        reply = CliAgent("gemini", ("node.exe", "gemini.js"), runner).invoke("Teste", 30)
        self.assertEqual(
            (reply.status, reply.error_code), ("permission_denied", "workspace_untrusted")
        )

    def test_falhas_nao_viram_cota(self):
        for runner, expected in [
            (FakeRunner("", 1), "unknown"),
            (FakeRunner("texto", 0), "unknown"),
            (FakeRunner('{"error":"permission_denied"}', 1), "permission_denied"),
            (FakeRunner(error=subprocess.TimeoutExpired("synthetic", 1)), "unknown"),
            (FakeRunner(error=FileNotFoundError()), "unavailable"),
            (FakeRunner("x" * 262145), "unknown"),
        ]:
            with self.subTest(expected=expected):
                reply = CliAgent("claude", ("claude.exe",), runner).invoke("Teste", 30)
                self.assertEqual(reply.status, expected)
                self.assertIsNone(reply.content)

    def test_cli_real_bloqueada_sem_contencao_validada(self):
        reply = CliAgent("claude", ("claude.exe",)).invoke("Teste", 30)
        self.assertEqual(reply.status, "unavailable")
        self.assertEqual(reply.error_code, "containment_unverified")

    def test_discovery_nao_retorna_scripts_de_shell(self):
        for command in discover_commands().values():
            self.assertNotIn(command[0].lower().rsplit(".", 1)[-1], {"ps1", "cmd", "bat"})
