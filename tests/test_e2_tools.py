"""Testes das ferramentas de leitura da e2: comando fixo, sem shell, sem escrita exposta."""

import subprocess
import tempfile
import unittest
from pathlib import Path

from central_ia.e2_tools import E2Tools

_HOST = "ubuntu@10.0.0.9"


class _Runner:
    """Dublê de `subprocess.run`: guarda os comandos e devolve uma saída pronta."""

    def __init__(self, stdout="active\n", returncode=0, error=None):
        self.calls = []
        self._result = subprocess.CompletedProcess([], returncode, stdout, "")
        self._error = error

    def __call__(self, command, **kwargs):
        self.calls.append((command, kwargs))
        if self._error:
            raise self._error
        return self._result


class E2ToolsTests(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._dir.cleanup)
        self.key = Path(self._dir.name) / "chave"
        self.key.write_text("x", encoding="utf-8")

    def _tools(self, runner):
        return E2Tools(_HOST, self.key, runner).tools()

    def test_only_read_tools_are_exposed(self):
        tools = self._tools(_Runner())

        self.assertEqual(set(tools), {"e2_status", "e2_logs", "e2_memoria"})
        self.assertFalse(any("restart" in name or "reinic" in name for name in tools))

    def test_each_tool_runs_one_fixed_operation_without_shell(self):
        for name, operation in (
            ("e2_status", "status"),
            ("e2_logs", "logs"),
            ("e2_memoria", "memoria"),
        ):
            runner = _Runner()
            self._tools(runner)[name].handler({"qualquer": "; id"})

            command, kwargs = runner.calls[0]
            self.assertEqual(command[-2:], [_HOST, operation])
            self.assertIsInstance(command, list)
            self.assertFalse(kwargs.get("shell", False))
            self.assertIn("BatchMode=yes", command)
            self.assertIn("StrictHostKeyChecking=yes", command)

    def test_arguments_never_reach_the_command(self):
        runner = _Runner()
        self._tools(runner)["e2_logs"].handler({"x": "rm -rf /", "y": "restart"})

        self.assertNotIn("rm -rf /", " ".join(runner.calls[0][0]))
        self.assertNotIn("restart", runner.calls[0][0])

    def test_output_is_clipped_to_the_tail(self):
        text = self._tools(_Runner(stdout="a" * 5000 + "FIM"))["e2_logs"].handler({})

        self.assertLessEqual(len(text), 4000)
        self.assertTrue(text.endswith("FIM"))

    def test_failures_become_short_text(self):
        failed = self._tools(_Runner(returncode=255))["e2_status"].handler({})
        timeout = self._tools(_Runner(error=subprocess.TimeoutExpired("ssh", 20)))[
            "e2_status"
        ].handler({})
        missing = self._tools(_Runner(error=FileNotFoundError()))["e2_status"].handler({})

        self.assertIn("código 255", failed)
        self.assertIn("inacessível", timeout)
        self.assertIn("inacessível", missing)

    def test_rejects_bad_host_and_missing_key(self):
        for host in ("ubuntu", "ubuntu@host; id", "-oProxyCommand=x@h", "a b@c", ""):
            with self.assertRaises(ValueError, msg=host):
                E2Tools(host, self.key)
        with self.assertRaises(ValueError):
            E2Tools(_HOST, Path(self._dir.name) / "nao-existe")

    def test_demo_tool_can_be_turned_off(self):
        from central_ia.mcp_http_server import _base_tools

        self.assertIn("agora", _base_tools({}))
        self.assertIn("agora", _base_tools({"MCP_DEMO": "1"}))
        self.assertEqual(_base_tools({"MCP_DEMO": "0"}), {})

    def test_server_loads_module_only_with_variables(self):
        from central_ia.mcp_http_server import _optional_modules

        self.assertNotIn("e2_status", _optional_modules({}))
        tools = _optional_modules({"E2_OPS_HOST": _HOST, "E2_OPS_KEY": str(self.key)})
        self.assertIn("e2_status", tools)


if __name__ == "__main__":
    unittest.main()
