"""Avaliação automática de uma execução do benchmark F3: tentativas, mutantes, janela do gateway."""

import contextlib
import importlib.util
import io
import json
import shutil
import sqlite3
import tempfile
import unittest
from dataclasses import asdict, fields
from datetime import UTC, datetime
from pathlib import Path

from central_ia.bench import (
    MIN_PROMPT_EVAL_COUNT,
    MUTATIONS,
    ModelRank,
    RunScore,
    ToolPart,
    best_by_task,
    build_prompt_text,
    gateway_tokens_per_second,
    generation_rate,
    kill_mutants,
    load_scores,
    load_tool_parts,
    parse_attempts,
    parse_ollama_verbose,
    prompt_truncated,
    rank_models,
    run_grade,
    score_run,
    top_for_review,
    well_formed_ratio,
)
from central_ia.brief import estimate_tokens
from central_ia.omniroute_logs import GatewayCall

ROOT = Path(__file__).resolve().parent.parent
BENCH = ROOT / "examples" / "bench_f3"
INVENTORY = BENCH / "t3_testes" / "inventory.py"
SCRIPT = ROOT / "scripts" / "bench_f3.py"

IMPORT = "from examples.bench_f3.t3_testes.inventory import Inventory\n"
ONLY_TOTAL = (
    "import unittest\n" + IMPORT + "\n\n"
    "class T(unittest.TestCase):\n"
    "    def test_total(self):\n"
    "        inv = Inventory()\n"
    "        inv.add('a', 1)\n"
    "        inv.add('b', 2)\n"
    "        inv.add('c', 3)\n"
    "        self.assertEqual(inv.total(), 6)\n"
)
COMPLETE = (
    ONLY_TOTAL + "\n    def test_low_stock_exclusivo(self):\n"
    "        inv = Inventory()\n"
    "        inv.add('b', 5)\n"
    "        inv.add('a', 2)\n"
    "        self.assertEqual(inv.low_stock(5), ['a'])\n"
    "\n    def test_remove_sem_saldo(self):\n"
    "        inv = Inventory()\n"
    "        inv.add('a', 2)\n"
    "        with self.assertRaises(ValueError):\n"
    "            inv.remove('a', 3)\n"
    "        with self.assertRaises(ValueError):\n"
    "            inv.remove('z', 1)\n"
)

CALL_LOGS = (
    "CREATE TABLE call_logs (id TEXT, timestamp TEXT, model TEXT, provider TEXT, "
    "combo_name TEXT, combo_step_id TEXT, status INTEGER, error_type TEXT, duration INTEGER, "
    "tokens_in INTEGER, tokens_out INTEGER)"
)


def load_script():
    spec = importlib.util.spec_from_file_location("bench_f3", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class ParseAttemptsTest(unittest.TestCase):
    """Leitura de `tentativas: N` do resultado.md."""

    def test_parse_attempts(self) -> None:
        """Número válido vira inteiro; ausência ou lixo viram None."""
        self.assertEqual(parse_attempts("tentativas: 2\n"), 2)
        self.assertEqual(parse_attempts("situacao: ok\ntentativas: 0\ntestes: ok\n"), 0)
        self.assertIsNone(parse_attempts(""))
        self.assertIsNone(parse_attempts(None))
        self.assertIsNone(parse_attempts("tentativas: x"))


class ScoreRunTest(unittest.TestCase):
    """Nota de uma execução numa worktree falsa."""

    def setUp(self) -> None:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.worktree = Path(directory.name) / "wt"
        shutil.copytree(BENCH, self.worktree / "examples" / "bench_f3", ignore=_skip_pycache)

    def test_sem_resultado_md(self) -> None:
        """Sem `.tarefa/resultado.md` a nota marca sem_resultado, sem exceção."""
        score = score_run(self.worktree, "modelo-a", "t1_modulo", 1)
        self.assertTrue(score.sem_resultado)
        self.assertIsNone(score.tentativas)
        self.assertFalse(score.testes_ok)
        self.assertIsNone(score.mutantes_mortos)

    def test_t1_com_solucao_e_resultado(self) -> None:
        """Com solução correta e resultado.md, testes_ok e tentativas aparecem."""
        (self.worktree / "examples/bench_f3/t1_modulo/duration.py").write_text(
            _REFERENCE_DURATION, encoding="utf-8"
        )
        tarefa = self.worktree / ".tarefa"
        tarefa.mkdir()
        (tarefa / "resultado.md").write_text("situacao: ok\ntentativas: 2\n", encoding="utf-8")
        score = score_run(self.worktree, "modelo-a", "t1_modulo", 2)
        self.assertTrue(score.testes_ok)
        self.assertTrue(score.ruff_ok)
        self.assertFalse(score.sem_resultado)
        self.assertEqual(score.tentativas, 2)
        self.assertEqual((score.modelo, score.tarefa, score.execucao), ("modelo-a", "t1_modulo", 2))

    def test_t2_legado_reprova_ruff(self) -> None:
        """O legado original passa nos testes mas falha no ruff do brief (--select ANN,D,T20)."""
        score = score_run(self.worktree, "modelo-a", "t2_refatoracao", 1)
        self.assertTrue(score.testes_ok)
        self.assertFalse(score.ruff_ok)

    def test_t3_calcula_mutantes(self) -> None:
        """Na t3 a nota inclui quantos mutantes o teste do modelo matou."""
        (self.worktree / "examples/bench_f3/t3_testes/test_inventory.py").write_text(
            COMPLETE, encoding="utf-8"
        )
        score = score_run(self.worktree, "modelo-a", "t3_testes", 1)
        self.assertTrue(score.testes_ok)
        self.assertEqual(score.mutantes_mortos, 3)


class MutantsTest(unittest.TestCase):
    """Mutações fixas de inventory.py."""

    def kill(self, test_source: str) -> int:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        test_file = Path(directory.name) / "test_inventory.py"
        test_file.write_text(test_source, encoding="utf-8")
        return kill_mutants(test_file, INVENTORY, Path(directory.name) / "work")

    def test_mutantes(self) -> None:
        """Teste parcial mata 1, completo mata 3, vazio mata 0."""
        self.assertEqual(self.kill(ONLY_TOTAL), 1)
        self.assertEqual(self.kill(COMPLETE), 3)
        self.assertEqual(self.kill(""), 0)

    def test_teste_quebrado_nao_mata_nada(self) -> None:
        """Teste que já falha contra o original não conta como matador de mutante."""
        self.assertEqual(self.kill("raise RuntimeError('quebrado')\n"), 0)

    def test_mutacoes_aplicam(self) -> None:
        """Cada mutação casa exatamente uma vez com o inventory.py original."""
        original = INVENTORY.read_text(encoding="utf-8")
        self.assertEqual(len(MUTATIONS), 3)
        for antigo, novo in MUTATIONS:
            self.assertEqual(original.count(antigo), 1, antigo)
            self.assertNotEqual(antigo, novo)


class AvaliarCliTest(unittest.TestCase):
    """Subcomando `avaliar`: janela do gateway e linha JSONL."""

    def setUp(self) -> None:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        base = Path(directory.name)
        self.db = base / "storage.sqlite"
        self.out = base / "bench" / "resultados.jsonl"
        self.worktree = base / "wt"
        shutil.copytree(BENCH, self.worktree / "examples" / "bench_f3", ignore=_skip_pycache)
        connection = sqlite3.connect(self.db)
        connection.execute(CALL_LOGS)
        connection.commit()
        connection.close()
        self.module = load_script()

    def add_call(
        self, model: str, timestamp: str = "2026-10-20T11:00:00.000Z", status: int = 200
    ) -> None:
        connection = sqlite3.connect(self.db)
        connection.execute(
            "INSERT INTO call_logs VALUES (?, ?, ?, 'ollama', 'bench', NULL, ?, NULL, 10, 1, 1)",
            (f"c-{model}-{timestamp}-{status}", timestamp, model, status),
        )
        connection.commit()
        connection.close()

    def run_avaliar(self, modelo: str = "modelo-a") -> tuple[int, str, str]:
        argv = [
            "avaliar", modelo, "t1_modulo", "1", str(self.worktree),
            "--janela", "2026-10-20T10:00:00Z", "2026-10-20T12:00:00Z",
            "--db", str(self.db), "--saida", str(self.out),
        ]  # fmt: skip
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = self.module.main(argv)
        return code, out.getvalue(), err.getvalue()

    def test_modelo_diferente_recusado(self) -> None:
        """Chamada de outro modelo na janela: sai 1 e não grava nada."""
        self.add_call("modelo-a")
        self.add_call("outro")
        code, _, err = self.run_avaliar()
        self.assertEqual(code, 1)
        self.assertIn("outro", err)
        self.assertFalse(self.out.exists())

    def test_linha_jsonl(self) -> None:
        """Só chamadas do modelo pedido: sai 0, imprime ok e grava uma linha com as 8 chaves."""
        self.add_call("modelo-a")
        self.add_call("outro", "2026-10-20T15:00:00.000Z")  # fora da janela
        code, out, _ = self.run_avaliar()
        self.assertEqual(code, 0)
        self.assertEqual(out.strip(), "ok")
        lines = self.out.read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(lines), 1)
        row = json.loads(lines[0])
        self.assertEqual(set(row), {f.name for f in fields(RunScore)})
        self.assertEqual(len(row), 8)
        self.run_avaliar()
        self.assertEqual(len(self.out.read_text(encoding="utf-8").splitlines()), 2)

    def test_falha_com_nome_do_combo_ignorada(self) -> None:
        """Chamada 500 gravada com o nome do combo não bloqueia a avaliação."""
        self.add_call("modelo-a")
        self.add_call("local-coding", "2026-10-20T11:05:00.000Z", status=500)
        code, out, _ = self.run_avaliar()
        self.assertEqual(code, 0)
        self.assertEqual(out.strip(), "ok")
        self.assertEqual(len(self.out.read_text(encoding="utf-8").splitlines()), 1)

    def test_janela_so_com_falhas_recusada(self) -> None:
        """Sem nenhuma chamada 200 do modelo pedido: sai 1 e não grava nada."""
        self.add_call("local-coding", status=500)
        self.add_call("modelo-a", "2026-10-20T11:05:00.000Z", status=499)
        code, _, err = self.run_avaliar()
        self.assertEqual(code, 1)
        self.assertIn("não tem chamada", err)
        self.assertFalse(self.out.exists())

    def test_janela_vazia_recusada(self) -> None:
        """Janela sem chamadas: sai 1 e não grava nada."""
        code, _, err = self.run_avaliar()
        self.assertEqual(code, 1)
        self.assertIn("não tem chamada", err)
        self.assertFalse(self.out.exists())

    def test_uso_invalido(self) -> None:
        """Tarefa desconhecida é uso inválido: saída 2."""
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as raised:
            self.module.main(["avaliar", "m", "t9", "1", str(self.worktree), "--janela", "a", "b"])
        self.assertEqual(raised.exception.code, 2)

    def test_banco_ausente(self) -> None:
        """Banco inexistente é erro conhecido: stderr e saída 1."""
        self.db.unlink()
        code, _, err = self.run_avaliar()
        self.assertEqual(code, 1)
        self.assertTrue(err.strip())
        self.assertFalse(self.out.exists())


def _skip_pycache(_directory: str, names: list[str]) -> list[str]:
    return [name for name in names if name == "__pycache__"]


_REFERENCE_DURATION = '''"""Conversão de durações."""

import re

_UNITS = {"d": 86400, "h": 3600, "m": 60, "s": 1}


def parse_duration(text: str) -> int:
    """Converte `1h30m` em segundos."""
    if not isinstance(text, str):
        raise TypeError("texto esperado")
    parts = text.split()
    if not parts or not re.fullmatch(r"(\\d+[dhms])+", "".join(parts)):
        raise ValueError("duração inválida")
    return sum(int(n) * _UNITS[u] for n, u in re.findall(r"(\\d+)([dhms])", "".join(parts)))
'''


VERBOSE_STATS = """total duration:       9.0353431s
load duration:        8.3793208s
prompt eval count:    70 token(s)
prompt eval duration: 203.751ms
prompt eval rate:     343.56 tokens/s
eval count:           39 token(s)
eval duration:        448.338ms
eval rate:            86.99 tokens/s
"""
EXPORT_DIR = ROOT / ".central-ia" / "bench-f3"
SEM_EXPORT = unittest.skipUnless(
    (EXPORT_DIR / "export-prova-f2e-env.json").exists(), "exports locais do bench F3 fora do git"
)


def parts(good: int, bad: int, denied: int = 0) -> list[ToolPart]:
    return (
        [ToolPart("read", "completed")] * good
        + [ToolPart("read", "error")] * bad
        + [ToolPart("shell", "permission.rejected")] * denied
    )


def gateway_call(tokens_out: int, duration_ms: int, status: int = 200) -> GatewayCall:
    return GatewayCall(
        "c", datetime(2026, 10, 20, tzinfo=UTC), "m", "ollama", "bench", None,
        status, None, duration_ms, 10, tokens_out,
    )  # fmt: skip


class GenerationRateTest(unittest.TestCase):
    """Taxa de geração a partir de contagem e duração em ns."""

    def test_generation_rate(self) -> None:
        self.assertEqual(generation_rate(150, 10_000_000_000), 15.0)
        with self.assertRaises(ValueError):
            generation_rate(150, 0)


class ParseOllamaVerboseTest(unittest.TestCase):
    """Leitura das estatísticas de `ollama run --verbose`."""

    def test_parse_ollama_verbose(self) -> None:
        self.assertEqual(
            parse_ollama_verbose(VERBOSE_STATS),
            {
                "prompt eval count": 70.0,
                "prompt eval rate": 343.56,
                "eval count": 39.0,
                "eval rate": 86.99,
            },
        )

    def test_campo_ausente(self) -> None:
        text = VERBOSE_STATS.replace("\neval rate:            86.99 tokens/s", "")
        with self.assertRaisesRegex(KeyError, "eval rate"):
            parse_ollama_verbose(text)

    def test_prompt_eval_rate_nao_vale_como_eval_rate(self) -> None:
        text = "\n".join(line for line in VERBOSE_STATS.splitlines() if "86.99" not in line)
        with self.assertRaisesRegex(KeyError, "eval rate"):
            parse_ollama_verbose(text)


class WellFormedRatioTest(unittest.TestCase):
    """Proporção de chamadas de ferramenta bem formadas."""

    def test_well_formed_ratio(self) -> None:
        self.assertEqual(well_formed_ratio(parts(9, 1)), 0.9)
        self.assertEqual(well_formed_ratio(parts(8, 2)), 0.8)
        self.assertEqual(well_formed_ratio(parts(5, 0, denied=5)), 1.0)
        with self.assertRaises(ValueError):
            well_formed_ratio([])

    @SEM_EXPORT
    def test_load_tool_parts_das_fixtures(self) -> None:
        env = load_tool_parts((EXPORT_DIR / "export-prova-f2e-env.json").read_text("utf-8-sig"))
        self.assertEqual([p.estado for p in env], ["permission.rejected", "completed", "completed"])
        bash = load_tool_parts((EXPORT_DIR / "export-prova-f2e-bash.json").read_text("utf-8-sig"))
        self.assertEqual([(p.nome, p.estado) for p in bash], [("shell", "permission.rejected")])
        self.assertEqual(well_formed_ratio(env), 1.0)


class GatewayCrossCheckTest(unittest.TestCase):
    """Conferência cruzada de tokens/s pelo gateway."""

    def test_tokens_por_segundo_do_gateway(self) -> None:
        calls = [gateway_call(100, 5000), gateway_call(50, 5000), gateway_call(0, 100, status=500)]
        self.assertEqual(gateway_tokens_per_second(calls), 15.0)
        self.assertIsNone(gateway_tokens_per_second([]))


class PromptTest(unittest.TestCase):
    """Prompt de ~8.900 tokens e critério de truncamento."""

    def test_prompt_truncado(self) -> None:
        self.assertTrue(prompt_truncated(MIN_PROMPT_EVAL_COUNT - 1))
        self.assertFalse(prompt_truncated(MIN_PROMPT_EVAL_COUNT))

    def test_prompt_9k(self) -> None:
        self.assertTrue(8800 <= estimate_tokens(build_prompt_text()) <= 9000)

    def test_leitura_utf8_sig(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            verbose = Path(directory) / "verbose.txt"
            verbose.write_text(VERBOSE_STATS, encoding="utf-8-sig")
            export = Path(directory) / "export.json"
            export.write_text('{"messages": []}', encoding="utf-8-sig")
            module = load_script()
            self.assertEqual(module.read_text(verbose), VERBOSE_STATS)
            self.assertEqual(module.read_text(export), '{"messages": []}')


@SEM_EXPORT
class EliminatoriosCliTest(unittest.TestCase):
    """Subcomandos `prompt` e `eliminatorios`."""

    def setUp(self) -> None:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.base = Path(directory.name)
        self.module = load_script()
        self.export = EXPORT_DIR / "export-prova-f2e-env.json"

    def verbose_file(self, count: int = 8900, rate: float = 400.0, eval_rate: float = 50.0) -> Path:
        path = self.base / "verbose.txt"
        path.write_text(
            f"prompt eval count:    {count} token(s)\nprompt eval rate:     {rate} tokens/s\n"
            f"eval count:           100 token(s)\neval rate:            {eval_rate} tokens/s\n",
            encoding="utf-8-sig",
        )
        return path

    def run_main(self, argv: list[str]) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = self.module.main(argv)
        return code, out.getvalue(), err.getvalue()

    def eliminatorios(self, verbose: Path) -> tuple[int, str, str]:
        return self.run_main(
            ["eliminatorios", "m", "--verbose", str(verbose), "--export", str(self.export)]
        )

    def test_todos_passam(self) -> None:
        code, out, _ = self.eliminatorios(self.verbose_file())
        self.assertEqual(code, 0)
        self.assertEqual(len(out.strip().splitlines()), 5)
        self.assertNotIn("não", out)

    def test_lento_reprova(self) -> None:
        code, out, _ = self.eliminatorios(self.verbose_file(eval_rate=14.9))
        self.assertEqual(code, 1)
        self.assertIn("não", out)

    def test_prompt_truncado_reprova(self) -> None:
        code, _, _ = self.eliminatorios(self.verbose_file(count=7999))
        self.assertEqual(code, 1)

    def test_leitura_lenta_reprova(self) -> None:
        code, _, _ = self.eliminatorios(self.verbose_file(count=9000, rate=100.0))
        self.assertEqual(code, 1)

    def test_campo_ausente(self) -> None:
        path = self.base / "verbose.txt"
        path.write_text("eval count: 1 token(s)\n", encoding="utf-8")
        code, _, err = self.eliminatorios(path)
        self.assertEqual(code, 1)
        self.assertIn("prompt eval count", err)

    def test_prompt_grava_arquivo(self) -> None:
        saida = self.base / "sub" / "prompt-9k.txt"
        code, _, _ = self.run_main(["prompt", "--saida", str(saida)])
        self.assertEqual(code, 0)
        self.assertEqual(saida.read_text(encoding="utf-8"), build_prompt_text())


def make_score(
    modelo="m", tarefa="t1_modulo", execucao=1, testes=True, ruff=True, tentativas=1, mutantes=None
):
    return RunScore(modelo, tarefa, execucao, testes, ruff, tentativas, False, mutantes)


class RunGradeTest(unittest.TestCase):
    def test_perfeita(self) -> None:
        self.assertAlmostEqual(run_grade(make_score()), 1.0)

    def test_tres_tentativas(self) -> None:
        self.assertAlmostEqual(run_grade(make_score(tentativas=3)), 0.7)

    def test_testes_falhando(self) -> None:
        self.assertAlmostEqual(run_grade(make_score(testes=False)), 0.5)

    def test_tentativas_ausente_ou_invalida_valem_tres(self) -> None:
        esperado = run_grade(make_score(tentativas=3))
        for valor in (None, 0, 4):
            self.assertAlmostEqual(run_grade(make_score(tentativas=valor)), esperado)

    def test_t3_mutantes(self) -> None:
        score = make_score(tarefa="t3_testes", tentativas=1, mutantes=2)
        self.assertAlmostEqual(run_grade(score), 0.5 * 2 / 3 + 0.2 + 0.3)

    def test_t3_sem_mutantes_ou_testes_falhando(self) -> None:
        self.assertAlmostEqual(run_grade(make_score(tarefa="t3_testes", mutantes=None)), 0.5)
        self.assertAlmostEqual(
            run_grade(make_score(tarefa="t3_testes", testes=False, mutantes=3)), 0.5
        )


class RankingTest(unittest.TestCase):
    def test_rank_media_e_ordem(self) -> None:
        scores = [
            make_score("a", "t1_modulo", 1),
            make_score("a", "t1_modulo", 2, testes=False),
            make_score("b", "t1_modulo", 1),
            make_score("b", "t1_modulo", 2),
        ]
        ranks = rank_models(scores)
        self.assertEqual([r.modelo for r in ranks], ["b", "a"])
        self.assertAlmostEqual(ranks[1].por_tarefa["t1_modulo"], 0.75)
        self.assertAlmostEqual(ranks[0].total, 1.0)

    def test_best_by_task_empates(self) -> None:
        ranks = [
            ModelRank("a", {"t1": 1.0, "t2": 0.5}, 0.75),
            ModelRank("b", {"t1": 1.0, "t2": 0.9}, 0.95),
            ModelRank("c", {"t1": 1.0, "t2": 0.9}, 0.95),
        ]
        self.assertEqual(best_by_task(ranks), {"t1": "b", "t2": "b"})
        self.assertEqual(best_by_task(ranks, {"a": 5, "b": 9, "c": 2})["t2"], "c")

    def test_best_by_task_maior_total_vence_empate(self) -> None:
        ranks = [ModelRank("a", {"t1": 1.0}, 0.6), ModelRank("b", {"t1": 1.0}, 0.9)]
        self.assertEqual(best_by_task(ranks), {"t1": "b"})

    def test_top_for_review(self) -> None:
        def ranks(count):
            return [ModelRank(f"m{i}", {}, 1 - i / 10) for i in range(count)]

        self.assertEqual(top_for_review(ranks(6)), ["m0", "m1", "m2"])
        self.assertEqual(top_for_review(ranks(6), n=9), ["m0", "m1", "m2"])
        self.assertEqual(top_for_review(ranks(6), n=1), ["m0", "m1"])
        self.assertEqual(top_for_review(ranks(1)), ["m0"])
        self.assertEqual(top_for_review([]), [])


class ResumoCliTest(unittest.TestCase):
    def setUp(self) -> None:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.base = Path(directory.name)
        self.module = load_script()

    def run_main(self, argv: list[str]) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = self.module.main(argv)
        return code, out.getvalue(), err.getvalue()

    def write_jsonl(self, scores: list[RunScore]) -> Path:
        path = self.base / "resultados.jsonl"
        lines = [json.dumps(asdict(score)) for score in scores]
        path.write_text("\n" + "\n\n".join(lines) + "\n", encoding="utf-8-sig")
        return path

    def test_load_scores_ignora_brancas(self) -> None:
        path = self.write_jsonl([make_score("a"), make_score("b")])
        self.assertEqual([s.modelo for s in load_scores(path)], ["a", "b"])

    def test_resumo(self) -> None:
        path = self.write_jsonl(
            [
                make_score("alfa", "t1_modulo", 1),
                make_score("alfa", "t2_refatoracao", 1, tentativas=3),
                make_score("beta", "t1_modulo", 1, testes=False),
                make_score("beta", "t2_refatoracao", 1, testes=False),
            ]
        )
        code, out, _ = self.run_main(["resumo", "--arquivo", str(path)])
        self.assertEqual(code, 0)
        self.assertIn("alfa | 1.00 | 0.70 | - | 0.85", out)
        self.assertIn("beta | 0.50 | 0.50 | - | 0.50", out)
        self.assertIn("t1_modulo: alfa", out)
        self.assertIn("revisar diff: alfa, beta", out)

    def test_arquivo_ausente(self) -> None:
        code, _, err = self.run_main(["resumo", "--arquivo", str(self.base / "nao.jsonl")])
        self.assertEqual(code, 1)
        self.assertTrue(err)


if __name__ == "__main__":
    unittest.main()
