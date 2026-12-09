"""Registro de uso do executor local: segurança, concorrência e relatório."""

import sqlite3
import tempfile
import threading
import unittest
from pathlib import Path

from central_ia.usage import KINDS, UsageLog

FAKE_ID = ".".join(["00", "000", "000"]) + "/" + "-".join(["0000", "00"])


class UsageLogTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.dir = Path(directory.name)
        self.path = self.dir / "usage.sqlite3"
        self.log = UsageLog(self.path)
        self.addCleanup(self.log.close)

    def call(self, log=None, **override):
        values = {
            "agent": "local-coding",
            "model": "gpt-oss:20b",
            "kind": "implementacao",
            "duration_s": 2.0,
            "status": "available",
            "error_code": None,
            "prompt_bytes": 100,
            "response_bytes": 200,
        }
        values.update(override)
        return (log or self.log).record_call(**values)

    def rows(self, sql):
        connection = sqlite3.connect(self.path)
        try:
            return connection.execute(sql).fetchall()
        finally:
            connection.close()

    def test_tipos_fixos(self):
        self.assertEqual(
            KINDS,
            ("implementacao", "correcao", "refatoracao", "teste", "documentacao", "outro"),
        )

    def test_registra_chamada_e_devolve_id(self):
        first, second = self.call(), self.call()
        self.assertIsInstance(first, int)
        self.assertGreater(second, first)
        self.assertEqual(self.rows("SELECT COUNT(*) FROM calls"), [(2,)])

    def test_modelo_ausente_vira_nao_informado(self):
        self.call(model=None)
        self.assertEqual(self.log.report()[0].model, "não informado")

    def test_tipo_fora_da_lista_levanta_valueerror(self):
        with self.assertRaises(ValueError):
            self.call(kind="qualquer")

    def test_banco_inacessivel_devolve_none(self):
        log = UsageLog(self.dir / "pasta_inexistente" / "usage.sqlite3")
        self.addCleanup(log.close)
        self.assertIsNone(self.call(log))

    def test_banco_corrompido_devolve_none(self):
        broken = self.dir / "quebrado.sqlite3"
        broken.write_bytes(b"lixo" * 200)
        log = UsageLog(broken)
        self.addCleanup(log.close)
        self.assertIsNone(self.call(log))

    def test_campos_livres_invalidos_sao_trocados_e_nada_sensivel_e_gravado(self):
        self.call(agent=FAKE_ID, error_code="com espaco")
        stored = self.rows("SELECT agent, error_code FROM calls")
        self.assertEqual(stored, [("invalido", "invalido")])
        everything = str(self.rows("SELECT * FROM calls")) + str(
            self.rows("SELECT * FROM outcomes")
        )
        self.assertNotIn(FAKE_ID, everything)

    def test_duas_threads_gravam_sem_perder_linhas(self):
        def worker():
            for _ in range(20):
                self.call()

        threads = [threading.Thread(target=worker) for _ in range(2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(self.rows("SELECT COUNT(*) FROM calls"), [(40,)])

    def test_resultado_de_id_inexistente_devolve_false(self):
        self.assertFalse(self.log.record_outcome(999, first_try_ok=True, corrections=0))

    def test_resultado_com_correcoes_negativas_levanta_valueerror(self):
        call_id = self.call()
        with self.assertRaises(ValueError):
            self.log.record_outcome(call_id, first_try_ok=True, corrections=-1)

    def test_relatorio_vazio_devolve_lista_vazia(self):
        self.assertEqual(self.log.report(), [])

    def test_relatorio_agrupa_por_modelo_e_tipo(self):
        a = self.call(duration_s=1.0)
        b = self.call(duration_s=2.0)
        self.call(duration_s=3.0, status="unknown", error_code="timeout")
        self.call(model="qwen3-coder:30b", kind="correcao", duration_s=4.0)
        self.assertTrue(self.log.record_outcome(a, first_try_ok=True, corrections=0))
        self.assertTrue(self.log.record_outcome(b, first_try_ok=False, corrections=2))
        gpt, qwen = self.log.report()
        self.assertEqual(
            (gpt.model, gpt.kind, gpt.calls, gpt.evaluated),
            ("gpt-oss:20b", "implementacao", 3, 2),
        )
        self.assertAlmostEqual(gpt.first_try_rate, 0.5)
        self.assertAlmostEqual(gpt.avg_corrections, 1.0)
        self.assertAlmostEqual(gpt.avg_duration_s, 2.0)
        self.assertAlmostEqual(gpt.error_rate, 1 / 3)
        self.assertEqual(
            (qwen.model, qwen.kind, qwen.calls, qwen.evaluated),
            ("qwen3-coder:30b", "correcao", 1, 0),
        )
        self.assertIsNone(qwen.first_try_rate)
        self.assertIsNone(qwen.avg_corrections)
        self.assertAlmostEqual(qwen.error_rate, 0.0)


if __name__ == "__main__":
    unittest.main()
