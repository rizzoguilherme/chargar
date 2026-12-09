"""Registro opcional de uso pelo controlador: modelo, tipo, resiliência a falhas do registro."""

import dataclasses
import tempfile
import unittest
from pathlib import Path

from central_ia.controller import Controller
from central_ia.usage import UsageLog
from tests.fakes import flow_fixture, result


class BrokenLog:
    def record_call(self, **kwargs):
        raise RuntimeError("banco quebrado")


class ControllerUsageTests(unittest.TestCase):
    def build(self, task, store, workspace, agents, usage, kind="implementacao"):
        verifier = lambda: True  # noqa: E731
        return Controller(store, workspace, agents, verifier, usage=usage, kind=kind)

    def test_registra_uma_linha_por_chamada_com_modelo_e_tipo(self):
        with flow_fixture() as (task, store, workspace, agents, _):
            with tempfile.TemporaryDirectory() as folder:
                log = UsageLog(Path(folder) / "usage.sqlite3")
                model_reply = dataclasses.replace(result(), model="gpt-oss:20b")
                agents["local-coding"].replies = [model_reply] * 3
                controller = self.build(task, store, workspace, agents, log)
                self.assertEqual(controller.run(task), "completed")
                rows = log.report()
                total = sum(row.calls for row in rows)
                prompts = sum(len(agent.prompts) for agent in agents.values())
                self.assertEqual(total, prompts)
                local = [row for row in rows if row.model == "gpt-oss:20b"]
                self.assertEqual(len(local), 1)
                self.assertEqual(local[0].kind, "implementacao")
                self.assertEqual(local[0].calls, len(agents["local-coding"].prompts))
                log.close()

    def test_falha_do_registro_nao_interrompe_a_tarefa(self):
        with flow_fixture() as (task, store, workspace, agents, _):
            controller = self.build(task, store, workspace, agents, BrokenLog())
            self.assertEqual(controller.run(task), "completed")

    def test_tipo_invalido_e_recusado_na_criacao(self):
        with flow_fixture() as (task, store, workspace, agents, _):
            with self.assertRaises(ValueError):
                self.build(task, store, workspace, agents, None, kind="qualquer")

    def test_sem_registro_o_comportamento_nao_muda(self):
        with flow_fixture() as (task, _, _, _, controller):
            self.assertEqual(controller.run(task), "completed")


if __name__ == "__main__":
    unittest.main()
