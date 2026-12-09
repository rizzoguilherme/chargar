"""Leitor dos registros do OmniRoute: janela, combo, falhas e somente leitura."""

import dataclasses
import sqlite3
import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path

from central_ia.omniroute_logs import GatewayCall, GatewayLogError, read_gateway_calls

COLUMNS = (
    "id TEXT, timestamp TEXT, model TEXT, provider TEXT, combo_name TEXT, combo_step_id TEXT, "
    "status INTEGER, error_type TEXT, duration INTEGER, tokens_in INTEGER, tokens_out INTEGER, "
    "request_summary TEXT"
)
INSERT = (
    "INSERT INTO call_logs VALUES (:id, :timestamp, :model, :provider, :combo_name, "
    ":combo_step_id, :status, :error_type, :duration, :tokens_in, :tokens_out, :request_summary)"
)


def utc(hour: int, minute: int = 0) -> datetime:
    return datetime(2026, 10, 20, hour, minute, tzinfo=UTC)


class ReadGatewayCallsTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "storage.sqlite"
        self.create(COLUMNS)

    def create(self, columns):
        connection = sqlite3.connect(self.path)
        try:
            connection.execute("DROP TABLE IF EXISTS call_logs")
            connection.execute(f"CREATE TABLE call_logs ({columns})")
            connection.commit()
        finally:
            connection.close()

    def insert(self, **override):
        values = {
            "id": "c1",
            "timestamp": "2026-10-20T11:00:00.000Z",
            "model": "qwen3-coder:30b",
            "provider": "ollama-local",
            "combo_name": "local-coding",
            "combo_step_id": None,
            "status": 200,
            "error_type": None,
            "duration": 1500,
            "tokens_in": 10,
            "tokens_out": 20,
            "request_summary": "texto ficticio",
        }
        values.update(override)
        connection = sqlite3.connect(self.path)
        try:
            connection.execute(INSERT, values)
            connection.commit()
        finally:
            connection.close()

    def read(self, since=None, until=None):
        return read_gateway_calls(self.path, since or utc(0), until or utc(23))

    def test_le_so_a_janela(self):
        self.insert(id="a", timestamp="2026-10-20T10:00:00.000Z")
        self.insert(id="b", timestamp="2026-10-20T11:00:00.000Z")
        self.insert(id="c", timestamp="2026-10-20T12:00:00.000Z")
        calls = self.read(utc(10, 30), utc(12))
        self.assertEqual([call.call_id for call in calls], ["b"])
        self.assertEqual(calls[0].timestamp, utc(11))
        self.assertEqual(calls[0].duration_ms, 1500)

    def test_ordena_por_timestamp(self):
        self.insert(id="tarde", timestamp="2026-10-20T12:00:00.000Z")
        self.insert(id="cedo", timestamp="2026-10-20T10:00:00.000Z")
        self.assertEqual([call.call_id for call in self.read()], ["cedo", "tarde"])

    def test_passo_do_combo(self):
        self.insert(id="s2", combo_step_id="local-coding-model-2-ollama-local-qwen3-coder-30b-x")
        self.insert(id="s1", combo_step_id="local-coding-model-1-ollama-local-gpt-oss-20b-x")
        self.insert(id="sn", combo_step_id=None)
        calls = {call.call_id: call for call in self.read()}
        self.assertEqual(calls["s2"].combo_step, 2)
        self.assertIs(calls["s2"].is_fallback, True)
        self.assertEqual(calls["s1"].combo_step, 1)
        self.assertIs(calls["s1"].is_fallback, False)
        self.assertIsNone(calls["sn"].combo_step)
        self.assertIs(calls["sn"].is_fallback, False)

    def test_falha(self):
        self.insert(status=500, error_type="server_error")
        (call,) = self.read()
        self.assertIs(call.is_failure, True)
        self.assertEqual(call.error_type, "server_error")

    def test_sucesso_nao_e_falha(self):
        self.insert()
        (call,) = self.read()
        self.assertIs(call.is_failure, False)

    def test_ignora_teste_de_conexao(self):
        self.insert(id="teste", model="connection-test")
        self.insert(id="real")
        self.assertEqual([call.call_id for call in self.read()], ["real"])

    def test_tokens_nulos_viram_zero(self):
        self.insert(tokens_in=None, tokens_out=None)
        (call,) = self.read()
        self.assertEqual((call.tokens_in, call.tokens_out), (0, 0))

    def test_datetime_ingenuo_recusado(self):
        with self.assertRaises(ValueError):
            read_gateway_calls(self.path, datetime(2026, 10, 20), utc(23))
        with self.assertRaises(ValueError):
            read_gateway_calls(self.path, utc(0), datetime(2026, 10, 21))

    def test_banco_ausente(self):
        missing = self.path.parent / "nao-existe.sqlite"
        with self.assertRaises(GatewayLogError):
            read_gateway_calls(missing, utc(0), utc(23))
        self.assertFalse(missing.exists())

    def test_coluna_faltando(self):
        self.create(COLUMNS.replace("combo_step_id TEXT, ", ""))
        with self.assertRaises(GatewayLogError):
            self.read()

    def test_abre_somente_leitura(self):
        self.insert()
        before = self.path.stat().st_mtime_ns
        self.read()
        self.assertEqual(self.path.stat().st_mtime_ns, before)
        connection = sqlite3.connect(self.path)
        try:
            (summary,) = connection.execute("SELECT request_summary FROM call_logs").fetchone()
        finally:
            connection.close()
        self.assertEqual(summary, "texto ficticio")
        names = {field.name for field in dataclasses.fields(GatewayCall)}
        self.assertFalse(names & {"request_summary", "error_summary", "request", "response"})


if __name__ == "__main__":
    unittest.main()
