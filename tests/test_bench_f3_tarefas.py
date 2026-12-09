"""Testes das 3 tarefas do benchmark F3 (briefs, pacotes e estado inicial de cada tarefa)."""

import subprocess
import sys
import unittest
from pathlib import Path

from central_ia.brief import check_brief, estimate_tokens
from central_ia.local_agent import ensure_safe

ROOT = Path(__file__).resolve().parent.parent
BENCH = ROOT / "examples" / "bench_f3"
TASKS = ("t1_modulo", "t2_refatoracao", "t3_testes")


def _ruff(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(  # noqa: S603
        [sys.executable, "-m", "ruff", "check", *args],
        cwd=ROOT,
        check=False,
        capture_output=True,
        text=True,
    )


class BenchF3TasksTest(unittest.TestCase):
    """Os briefs e o estado inicial das tarefas do benchmark."""

    def test_briefs_validos(self) -> None:
        """Cada brief passa no verificador de briefs."""
        for task in TASKS:
            text = (BENCH / task / "brief.md").read_text(encoding="utf-8")
            self.assertEqual(check_brief(text), [], task)

    def test_briefs_abaixo_do_teto(self) -> None:
        """Cada brief cabe nos 6.000 tokens estimados."""
        for task in TASKS:
            text = (BENCH / task / "brief.md").read_text(encoding="utf-8")
            self.assertLessEqual(estimate_tokens(text), 6000, task)

    def test_pacotes(self) -> None:
        """Os pacotes existem, para `python -m unittest examples.bench_f3...` funcionar."""
        self.assertTrue((BENCH / "__init__.py").is_file())
        for task in TASKS:
            self.assertTrue((BENCH / task / "__init__.py").is_file(), task)

    def test_t1_sem_solucao(self) -> None:
        """`duration.py` é o que o modelo escreve: não existe no repositório."""
        self.assertFalse((BENCH / "t1_modulo" / "duration.py").exists())
        self.assertTrue((BENCH / "t1_modulo" / "test_duration.py").is_file())

    def test_t2_legado_viola_ruff_mas_passa_nos_testes(self) -> None:
        """O legado reprova em ANN,D,T20 e seus testes passam (é o comportamento a preservar)."""
        folder = BENCH / "t2_refatoracao"
        self.assertNotEqual(_ruff("--isolated", "--select", "ANN,D,T20", str(folder)).returncode, 0)
        tests = subprocess.run(  # noqa: S603
            [
                sys.executable,
                "-m",
                "unittest",
                "examples.bench_f3.t2_refatoracao.test_legacy_stats",
            ],
            cwd=ROOT,
            check=False,
            capture_output=True,
            text=True,
        )
        self.assertEqual(tests.returncode, 0, tests.stderr)

    def test_t3_inventory_passa_ruff(self) -> None:
        """O `inventory.py` correto está limpo no Ruff padrão do projeto."""
        result = _ruff(str(BENCH / "t3_testes" / "inventory.py"))
        self.assertEqual(result.returncode, 0, result.stdout)

    def test_t3_sem_testes_prontos(self) -> None:
        """`test_inventory.py` é o que o modelo escreve: não existe no repositório."""
        self.assertFalse((BENCH / "t3_testes" / "test_inventory.py").exists())

    def test_sem_dado_sensivel(self) -> None:
        """Briefs e arquivos das tarefas passam no filtro de dados sensíveis."""
        for path in BENCH.rglob("*"):
            if path.suffix in {".md", ".py"}:
                ensure_safe(path.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
