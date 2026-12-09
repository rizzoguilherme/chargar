"""Persistência, concorrência e recuperação de tentativas."""

import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from central_ia.protocol import Task, make_message
from central_ia.store import StateConflict, Store


class StoreTests(unittest.TestCase):
    def test_snapshots_anteriores_sobrevivem_confirmacao(self):
        with (
            TemporaryDirectory() as folder,
            closing(Store(Path(folder) / "state.sqlite3")) as store,
        ):
            task = Task(str(uuid4()), "Teste", ("a.py",))
            store.create(task)
            body = {"before": {"a.py": "anterior"}, "source": {}, "target": {}, "files": {}}
            store.begin_application(task.task_id, body)
            store.finish_application(task.task_id)
            self.assertEqual(store.application_history(task.task_id), [body])

    def test_transicao_condicional_e_checkpoint_persistido(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "state.sqlite3"
            task = Task(str(uuid4()), "Teste", ("transform.py",))
            first, second = Store(path), Store(path)
            try:
                first.create(task)
                with self.assertRaises(StateConflict):
                    first.transition(task.task_id, "reviewing", "completed")
                first.transition(task.task_id, "pending", "planning")
                with self.assertRaises(StateConflict):
                    second.transition(task.task_id, "pending", "planning")
                self.assertEqual(second.checkpoint(task.task_id)["state"], "planning")
                msg = make_message(
                    task,
                    "controller",
                    "codex",
                    "task",
                    {"objective": "Teste", "allowed_files": ["transform.py"]},
                )
                first.append(msg)
                with self.assertRaises(StateConflict):
                    second.append(msg)
                attempt = first.start_attempt(task.task_id, "codex", "planning")
                self.assertEqual(second.checkpoint(task.task_id)["calls"], 1)
                self.assertEqual(second.unfinished(task.task_id)[0]["attempt_id"], attempt)
                first.finish_attempt(attempt, "available")
                self.assertEqual(second.unfinished(task.task_id), [])
                self.assertEqual(second.load(task.task_id), task)
            finally:
                first.close()
                second.close()

    def test_checkpoint_limitado_mas_contagem_duravel(self):
        with TemporaryDirectory() as folder:
            with closing(Store(Path(folder) / "state.sqlite3")) as store:
                task = Task(str(uuid4()), "Teste", ("transform.py",))
                store.create(task)
                for _ in range(25):
                    store.append(
                        make_message(
                            task,
                            "controller",
                            "codex",
                            "availability",
                            {"status": "available", "error_code": None},
                        )
                    )
                self.assertEqual(len(store.checkpoint(task.task_id)["messages"]), 20)
