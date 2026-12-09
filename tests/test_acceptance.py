"""Prova falsa completa com aceitação independente e código conhecido de teste."""

import importlib.util
import io
import unittest
from pathlib import Path

from tests.fakes import flow_fixture, result


def independent_verifier(function):
    path = Path(__file__).parents[1] / "examples/acceptance/test_transform.py"
    spec = importlib.util.spec_from_file_location("acceptance_contract", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.TransformContract.transform = staticmethod(function)
    outcome = unittest.TextTestRunner(stream=io.StringIO()).run(
        unittest.defaultTestLoader.loadTestsFromTestCase(module.TransformContract)
    )
    return outcome.wasSuccessful()


def trusted_transform(text: str) -> str:
    if not isinstance(text, str):
        raise TypeError("Entrada deve ser texto")
    return " ".join(text.split())


class AcceptanceTests(unittest.TestCase):
    def test_fluxo_com_aceitacao_independente(self):
        trusted_source = (
            "def normalize_spaces(text: str) -> str:\n"
            "    if not isinstance(text, str):\n"
            "        raise TypeError('Entrada deve ser texto')\n"
            "    return ' '.join(text.split())\n"
        )
        verified = []
        with flow_fixture() as (task, store, workspace, agents, controller):
            agents["local-coding"].replies = [result(trusted_source)]

            def verify():
                # Só a fixture confiável deste teste é aceita. Nunca importar proposta de IA.
                self.assertEqual(
                    (workspace.root / "transform.py").read_text(encoding="utf-8"), trusted_source
                )
                verified.append(independent_verifier(trusted_transform))
                return verified[-1]

            controller.verifier = verify
            self.assertEqual(controller.run(task), "completed")
            self.assertEqual(verified, [True])
            self.assertEqual(store.checkpoint(task.task_id)["context"]["reviewer"], "claude")

    def test_contrato_reprova_implementacao_incorreta(self):
        self.assertFalse(independent_verifier(lambda text: text))
