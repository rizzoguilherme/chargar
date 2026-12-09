import json
import unittest
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
ARQUIVO = RAIZ / "opencode.json"


def _config() -> dict:
    return json.loads(ARQUIVO.read_text(encoding="utf-8"))


class OpencodeConfigTest(unittest.TestCase):
    def test_bash_so_lista_permitida(self) -> None:
        bash = _config()["permission"]["bash"]
        self.assertEqual(bash["*"], "deny")
        permitidos = {k for k, v in bash.items() if v == "allow"}
        self.assertEqual(
            permitidos,
            {"pytest *", "python -m unittest *", "ruff *", "git diff*", "git status*"},
        )

    def test_negados(self) -> None:
        permission = _config()["permission"]
        for nome in ("webfetch", "websearch", "external_directory", "task", "question"):
            self.assertEqual(permission[nome], "deny", nome)

    def test_skills(self) -> None:
        self.assertEqual(
            _config()["permission"]["skill"],
            {"*": "deny", "executor-local": "allow", "secure-coding": "allow"},
        )

    def test_env_ilegivel(self) -> None:
        self.assertEqual(_config()["permission"]["read"]["*.env"], "deny")

    def test_sem_ask(self) -> None:
        self.assertNotIn('"ask"', json.dumps(_config()["permission"]))

    def test_sem_segredo_nem_modelo(self) -> None:
        texto = ARQUIVO.read_text(encoding="utf-8")
        for proibido in ("apiKey", "provider", "model"):
            self.assertNotIn(proibido, texto)

    def test_gitignore(self) -> None:
        linhas = (RAIZ / ".gitignore").read_text(encoding="utf-8").splitlines()
        self.assertIn(".tarefa/", linhas)
        self.assertIn(".opencode/skills/", linhas)


if __name__ == "__main__":
    unittest.main()
