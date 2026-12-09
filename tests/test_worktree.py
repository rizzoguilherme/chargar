"""Worktree de tarefa: cria só do commit, copia as skills do executor e recusa o que é proibido."""

import contextlib
import importlib.util
import io
import subprocess
import tempfile
import unittest
from pathlib import Path

from central_ia.worktree import (
    WorktreeError,
    cleanup_commands,
    create_worktree,
    opencode_command,
    validate_task_id,
    worktree_path,
)

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"


def load(name):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def git(repo: Path, *args: str) -> str:
    result = subprocess.run(  # noqa: S603
        ["git", *args],  # noqa: S607
        cwd=repo,
        check=True,
        capture_output=True,
        text=True,
    )
    return result.stdout


class WorktreeTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        base = Path(directory.name)
        self.repo = base / "repo"
        self.root = base / "wts"
        self.repo.mkdir()
        git(self.repo, "init", "-q")
        git(self.repo, "config", "user.email", "teste@exemplo.invalid")
        git(self.repo, "config", "user.name", "Teste")
        for skill in ("executor-local", "secure-coding"):
            self.add_file(f"skills/{skill}/SKILL.md", f"# {skill}\n")
        self.add_file("a.py", "x = 1\n")
        self.add_file(".gitignore", ".tarefa/\n.opencode/skills/\n")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "inicial")

    def add_file(self, name: str, content: str) -> None:
        path = self.repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")

    def test_id_invalido(self):
        for bad in ("A", "a--b", "-a", "a/b", "x" * 49):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                validate_task_id(bad)

    def test_caminho_padrao(self):
        self.assertEqual(
            worktree_path(Path("C:/dev/central-ia"), "t1"),
            Path("C:/dev/central-ia-wt/t1"),
        )

    def test_cria(self):
        path = create_worktree(self.repo, "t1", root=self.root)
        self.assertTrue((path / "a.py").exists())
        self.assertIn("tarefa/t1", git(self.repo, "branch", "--list", "tarefa/t1"))
        self.assertTrue((path / ".opencode/skills/executor-local/SKILL.md").exists())
        self.assertTrue((path / ".tarefa").is_dir())

    def test_so_rastreados_e_sem_alteracoes_pendentes(self):
        self.add_file("a.py", "x = 2\n")
        self.add_file("novo.py", "y = 1\n")
        before = git(self.repo, "status", "--porcelain")
        path = create_worktree(self.repo, "t1", root=self.root)
        self.assertEqual((path / "a.py").read_text(encoding="utf-8"), "x = 1\n")
        self.assertFalse((path / "novo.py").exists())
        self.assertEqual(git(self.repo, "status", "--porcelain"), before)

    def test_status_da_worktree_limpo(self):
        path = create_worktree(self.repo, "t1", root=self.root)
        self.assertEqual(git(path, "status", "--porcelain"), "")

    def test_pasta_existente(self):
        path = create_worktree(self.repo, "t1", root=self.root)
        marker = path / "meu.txt"
        marker.write_text("fica", encoding="utf-8")
        with self.assertRaises(WorktreeError):
            create_worktree(self.repo, "t1", root=self.root)
        self.assertEqual(marker.read_text(encoding="utf-8"), "fica")

    def test_proibido_rastreado(self):
        self.add_file("var/x.txt", "dado\n")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "var")
        with self.assertRaises(WorktreeError) as ctx:
            create_worktree(self.repo, "t1", root=self.root)
        self.assertIn("git worktree remove", str(ctx.exception))

    def test_skill_ausente(self):
        git(self.repo, "rm", "-rq", "skills/secure-coding")
        git(self.repo, "commit", "-q", "-m", "sem skill")
        with self.assertRaises(WorktreeError) as ctx:
            create_worktree(self.repo, "t1", root=self.root)
        self.assertIn("secure-coding", str(ctx.exception))

    def test_comandos(self):
        path = worktree_path(self.repo, "t1", root=self.root)
        commands = [*cleanup_commands(self.repo, "t1", root=self.root)]
        commands.append(opencode_command(path, "t1"))
        text = "\n".join(commands)
        self.assertIn(str(path), text)
        self.assertIn("t1", text)
        self.assertIn("OPENCODE_DISABLE_CLAUDE_CODE", text)
        self.assertNotIn("&&", text)

    def test_prompt_traz_o_protocolo(self):
        path = worktree_path(self.repo, "t1", root=self.root)
        text = opencode_command(path, "t1")
        for trecho in (
            ".tarefa/brief.md",
            ".tarefa/resultado.md",
            "em_andamento",
            "## Pronto quando",
            "3 tentativas",
            "concluida",
            "falhou",
        ):
            self.assertIn(trecho, text)
        self.assertEqual(text.count(chr(10)), 0)
        prompt = text.split("opencode run --standalone --title t1 ", 1)[1]
        self.assertTrue(prompt.startswith('"') and prompt.endswith('"'))
        self.assertNotIn('"', prompt[1:-1])
        self.assertNotIn("$", prompt)
        self.assertNotIn("`", prompt)

    def test_script_criar_e_limpeza(self):
        script = load("worktree_tarefa")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = script.main(["criar", "t2"], repo=self.repo, root=self.root)
        self.assertEqual(code, 0)
        self.assertIn("opencode run", out.getvalue())
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = script.main(["limpeza", "t2"], repo=self.repo, root=self.root)
        self.assertEqual(code, 0)
        self.assertIn("git worktree remove", out.getvalue())
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            code = script.main(["criar", "A"], repo=self.repo, root=self.root)
        self.assertEqual(code, 1)


if __name__ == "__main__":
    unittest.main()
