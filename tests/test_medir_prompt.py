import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import medir_prompt  # noqa: E402

from central_ia.code_mode import ServerCatalog  # noqa: E402
from central_ia.e2_restart import RestartGate  # noqa: E402
from central_ia.mcp_client import McpServer  # noqa: E402
from tests.test_mcp_code_mode import handshake_reply  # noqa: E402

_SYNTHETIC_KEY = "token-sentinela-0123456789abcdef0123456789"
_TOOL = {"name": "agora", "description": "Hora local", "inputSchema": {"type": "object"}}


def _transport(status=200):
    def send(url, headers, body, timeout):
        payload = json.loads(body)
        if status != 200:
            return status, b"{}"
        if (handshake := handshake_reply(payload)) is not None:
            return handshake
        result = {"tools": [_TOOL]}
        return 200, json.dumps({"jsonrpc": "2.0", "id": payload["id"], "result": result}).encode()

    return send


def _catalog(status=200):
    server = McpServer("casa", "http://127.0.0.1:8700/mcp", "PC de casa", _SYNTHETIC_KEY)
    return ServerCatalog([server], transport=_transport(status))


def _row(rows, mode):
    return next(row for row in rows if row["modo"] == mode)


class MeasureTests(unittest.TestCase):
    def test_total_is_prompt_plus_tools(self):
        defs = [{"type": "function", "function": {"name": "x", "description": "d" * 40}}]

        result = medir_prompt.measure("a" * 80, defs)

        self.assertEqual(result["prompt"], 20)
        self.assertGreater(result["tools"], 0)
        self.assertEqual(result["total"], result["prompt"] + result["tools"])

    def test_no_tools_costs_only_the_prompt(self):
        self.assertEqual(medir_prompt.measure("abcd", [])["total"], 1)


class ReportTests(unittest.TestCase):
    def test_without_catalog_every_mode_is_marked_partial(self):
        rows = medir_prompt.report(None)

        self.assertEqual({r["modo"] for r in rows}, {"conversa", "hibrido", "codigo"})
        self.assertTrue(all(r["total"] > 0 for r in rows))
        self.assertFalse(_row(rows, "hibrido")["completo"])
        self.assertFalse(_row(rows, "codigo")["completo"])

    def test_reachable_catalog_counts_its_tools_and_is_complete(self):
        rows = medir_prompt.report(_catalog())

        self.assertTrue(_row(rows, "hibrido")["completo"])
        self.assertGreater(_row(rows, "hibrido")["tools"], 0)
        self.assertTrue(_row(rows, "codigo")["completo"])

    def test_unreachable_server_is_flagged_not_silently_partial(self):
        rows = medir_prompt.report(_catalog(status=500))

        self.assertFalse(_row(rows, "hibrido")["completo"])

    def test_local_tools_are_counted(self):
        local = RestartGate(lambda: "ok").local_tools()

        without = _row(medir_prompt.report(_catalog()), "hibrido")["tools"]
        with_local = _row(medir_prompt.report(_catalog(), local), "hibrido")["tools"]

        self.assertGreater(with_local, without)

    def test_output_flags_partial_and_never_prints_secrets(self):
        text = medir_prompt.format_report(medir_prompt.report(_catalog(status=500)))

        self.assertIn("parcial", text)
        self.assertNotIn(_SYNTHETIC_KEY, text)


if __name__ == "__main__":
    unittest.main()
