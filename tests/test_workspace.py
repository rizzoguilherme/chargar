"""Fronteira de escrita e recuperação sem aplicação duplicada."""

import os
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import uuid4

from central_ia.protocol import Task
from central_ia.store import Store
from central_ia.workspace import Workspace, WorkspaceError


class WorkspaceTests(unittest.TestCase):
    def test_apenas_um_escritor(self):
        with TemporaryDirectory() as folder:
            first = Workspace(Path(folder), ("a.py",))
            second = Workspace(Path(folder), ("a.py",))
            with first.execution_lock():
                with self.assertRaises(WorkspaceError), second.execution_lock():
                    self.fail("Segundo escritor obteve lock")
            with second.execution_lock():
                self.assertEqual(second.snapshot(), {"a.py": None})

    def test_recusa_atributo_reparse_windows(self):
        from types import SimpleNamespace
        import stat

        with TemporaryDirectory() as folder:
            root = Path(folder)
            original = Path.lstat

            def reparse(path, *args, **kwargs):
                info = original(path, *args, **kwargs)
                if path == root:
                    return SimpleNamespace(
                        st_mode=info.st_mode, st_file_attributes=stat.FILE_ATTRIBUTE_REPARSE_POINT
                    )
                return info

            with patch.object(Path, "lstat", reparse), self.assertRaises(WorkspaceError):
                Workspace(root, ("a.py",))

    def test_concorrencia_recusada(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            workspace = Workspace(root, ("transform.py",))
            expected = workspace.snapshot()
            (root / "transform.py").write_text("externo", encoding="utf-8")
            with self.assertRaises(WorkspaceError):
                workspace.apply({"transform.py": "novo"}, expected)
            self.assertEqual((root / "transform.py").read_text(), "externo")

    def test_retomada_apos_primeiro_replace(self):
        with (
            TemporaryDirectory() as folder,
            closing(Store(Path(folder) / "state.sqlite3")) as store,
        ):
            root = Path(folder) / "demo"
            root.mkdir()
            task = Task(str(uuid4()), "Teste", ("a.py", "b.py"))
            store.create(task)
            workspace = Workspace(root, task.allowed_files)
            real_replace = os.replace
            count = 0

            def crash(source, target):
                nonlocal count
                count += 1
                if count == 2:
                    raise OSError("interrupção simulada")
                real_replace(source, target)

            with patch("central_ia.workspace.os.replace", side_effect=crash):
                with self.assertRaises(WorkspaceError):
                    workspace.apply(
                        {"a.py": "a", "b.py": "b"},
                        workspace.snapshot(),
                        store=store,
                        task_id=task.task_id,
                    )
            self.assertEqual((root / "a.py").read_text(), "a")
            Workspace(root, task.allowed_files).recover(store, task.task_id)
            self.assertEqual((root / "b.py").read_text(), "b")
            self.assertIsNone(store.pending_application(task.task_id))
            workspace.recover(store, task.task_id)

    def test_recusa_modificacao_durante_retomada(self):
        with (
            TemporaryDirectory() as folder,
            closing(Store(Path(folder) / "state.sqlite3")) as store,
        ):
            root = Path(folder)
            task = Task(str(uuid4()), "Teste", ("a.py",))
            store.create(task)
            workspace = Workspace(root, task.allowed_files)
            with patch("central_ia.workspace.os.replace", side_effect=OSError):
                with self.assertRaises(WorkspaceError):
                    workspace.apply(
                        {"a.py": "novo"}, workspace.snapshot(), store=store, task_id=task.task_id
                    )
            (root / "a.py").write_text("externo")
            with self.assertRaises(WorkspaceError):
                workspace.recover(store, task.task_id)

    def test_recusa_saida_e_symlink(self):
        with TemporaryDirectory() as folder:
            root = Path(folder) / "demo"
            root.mkdir()
            workspace = Workspace(root, ("a.py",))
            for name in ["../a.py", "C:/a.py", "//host/share/a.py", "b.py"]:
                with self.subTest(name=name), self.assertRaises(WorkspaceError):
                    workspace.apply({name: "novo"}, workspace.snapshot())
            outside = Path(folder) / "outside.py"
            outside.write_text("externo")
            try:
                (root / "a.py").symlink_to(outside)
            except OSError:
                self.skipTest("Windows sem privilégio para criar symlink")
            with self.assertRaises(WorkspaceError):
                workspace.snapshot()
