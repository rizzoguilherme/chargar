"""Interface local não ativa integração ou execução gerada implicitamente."""

import io
import logging
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from central_ia.__main__ import main, read_task
from central_ia.adapters import AgentReply
from central_ia.live_proof import read_proof


class CommandTests(unittest.TestCase):
    def test_probe_gemini_sem_chamar_outros_modelos(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            binary = root / "node.exe"
            binary.write_bytes(b"synthetic node")
            bundle = root / "bundle"
            bundle.mkdir()
            entry = bundle / "gemini.js"
            entry.write_text("synthetic entry")
            command = (str(binary), str(entry))
            with (
                patch("central_ia.__main__.STATE_ROOT", root / ".central-ia"),
                patch("central_ia.__main__.discover_commands", return_value={"gemini": command}),
                patch(
                    "central_ia.__main__.CliAgent.invoke",
                    return_value=AgentReply("available", '{"ok":true}'),
                ),
                patch("central_ia.__main__.LocalAgent.invoke", side_effect=AssertionError("rede")),
            ):
                self.assertEqual(main(["check", "--live", "--agent", "gemini"]), 0)
                self.assertTrue(
                    read_proof(
                        root / ".central-ia/agents/gemini-proof.json", command, name="gemini"
                    )
                )

    def test_probe_codex_explicito_grava_prova_do_papel(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            binary = root / "synthetic.exe"
            binary.write_bytes(b"synthetic executable")
            command = (str(binary),)
            with (
                patch("central_ia.__main__.STATE_ROOT", root / ".central-ia"),
                patch("central_ia.__main__.discover_commands", return_value={"codex": command}),
                patch(
                    "central_ia.__main__.CliAgent.invoke",
                    return_value=AgentReply("available", '{"ok":true}'),
                ),
                patch("central_ia.__main__.LocalAgent.invoke", side_effect=AssertionError("rede")),
            ):
                self.assertEqual(main(["check", "--live", "--agent", "codex"]), 0)
                self.assertTrue(
                    read_proof(root / ".central-ia/agents/codex-proof.json", command, name="codex")
                )

    def test_probe_claude_explicito_grava_evidencia_sem_chamar_local(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            binary = root / "synthetic.exe"
            binary.write_bytes(b"synthetic executable")
            command = (str(binary),)
            with (
                patch("central_ia.__main__.STATE_ROOT", root / ".central-ia"),
                patch("central_ia.__main__.discover_commands", return_value={"claude": command}),
                patch(
                    "central_ia.__main__.CliAgent.invoke",
                    return_value=AgentReply("available", '{"ok":true}'),
                ) as invoke,
                patch(
                    "central_ia.__main__.LocalAgent.invoke",
                    side_effect=AssertionError("rede local"),
                ),
            ):
                self.assertEqual(main(["check", "--live", "--agent", "claude"]), 0)
                self.assertEqual(invoke.call_count, 1)
                self.assertTrue(read_proof(root / ".central-ia/agents/claude-proof.json", command))

    def test_check_sem_rede(self):
        with patch("central_ia.__main__.LocalAgent.invoke", side_effect=AssertionError("rede")):
            self.assertEqual(main(["check"]), 0)

    def test_tarefa_invalida_nao_expoe_conteudo(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "task.json"
            path.write_text('{"objective":"synthetic","allowed_files":["../outside"]}')
            with self.assertRaises(ValueError):
                read_task(path)
            path.write_text('{"objective":"a","objective":"b","allowed_files":["a.py"]}')
            with self.assertRaises(ValueError):
                read_task(path)

    def test_run_aceita_tipo_e_prepara_o_registro_de_uso(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            task_path = Path(__file__).parents[1] / "examples/text_task.json"
            with (
                patch("central_ia.__main__.STATE_ROOT", root / ".central-ia"),
                patch("central_ia.__main__.rules_manifest", return_value=("synthetic rules", {})),
                patch("central_ia.__main__.discover_commands", return_value={}),
            ):
                self.assertEqual(main(["run", "--task", str(task_path), "--tipo", "teste"]), 2)
                self.assertTrue((root / ".central-ia/usage.sqlite3").is_file())
                with self.assertRaises(SystemExit) as invalid:
                    main(["run", "--task", str(task_path), "--tipo", "qualquer"])
                self.assertEqual(invalid.exception.code, 2)

    def test_run_e_status_sem_chamar_modelos_reais(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            output = io.StringIO()
            handler = logging.StreamHandler(output)
            logger = logging.getLogger("central_ia")
            logger.addHandler(handler)
            self.addCleanup(logger.removeHandler, handler)
            task_path = Path(__file__).parents[1] / "examples/text_task.json"
            with patch("central_ia.__main__.STATE_ROOT", root / ".central-ia"):
                self.assertEqual(main(["run", "--task", str(task_path)]), 2)
                from central_ia.store import Store

                store = Store(root / ".central-ia/state.sqlite3")
                try:
                    task_id = store.connection.execute("SELECT task_id FROM tasks").fetchone()[0]
                finally:
                    store.close()
                self.assertEqual(main(["status", "--task-id", task_id]), 2)
                self.assertEqual(main(["resume", "--task-id", task_id]), 2)
            self.assertNotIn("CENTRAL_IA_OMNIROUTE_KEY", output.getvalue())
