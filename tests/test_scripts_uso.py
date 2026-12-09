"""Scripts de uso: chamar_executor registra a chamada; relatorio_uso lê e grava resultados."""

import contextlib
import importlib.util
import io
import tempfile
import unittest
from pathlib import Path

from central_ia.adapters import AgentReply
from central_ia.usage import UsageLog

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"


def load(name):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class FakeAgent:
    name = "local-coding"

    def __init__(self, reply):
        self.reply = reply
        self.calls = 0

    def invoke(self, prompt, timeout):
        self.calls += 1
        return self.reply


def run(main, argv, **kwargs):
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
        try:
            code = main(argv, **kwargs)
        except SystemExit as exit_:
            code = exit_.code
    return code, out.getvalue()


class ChamarExecutorTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.dir = Path(directory.name)
        (self.dir / "spec.txt").write_text("especificação", encoding="utf-8")
        (self.dir / "testes.py").write_text("# testes", encoding="utf-8")
        self.argv = [str(self.dir / "spec.txt"), str(self.dir / "testes.py")]
        self.out = self.dir / "resposta.txt"
        self.db = self.dir / "usage.sqlite3"
        self.module = load("chamar_executor")

    def call(self, agent, extra, db=None):
        return run(
            self.module.main,
            [*self.argv, str(self.out), *extra],
            agent=agent,
            usage_path=db or self.db,
        )

    def test_registra_a_chamada_com_modelo_e_tipo(self):
        agent = FakeAgent(AgentReply("available", "resposta", model="gpt-oss:20b"))
        code, text = self.call(agent, ["--tipo", "implementacao"])
        self.assertEqual(code, 0)
        self.assertIn("registro #1", text)
        self.assertIn("gpt-oss:20b", text)
        self.assertEqual(self.out.read_text(encoding="utf-8"), "resposta")
        log = UsageLog(self.db)
        self.addCleanup(log.close)
        row = log.report()[0]
        self.assertEqual((row.model, row.kind, row.calls), ("gpt-oss:20b", "implementacao", 1))

    def test_tipo_invalido_sai_com_codigo_2_sem_chamar_o_executor(self):
        agent = FakeAgent(AgentReply("available", "resposta"))
        code, _ = self.call(agent, ["--tipo", "qualquer"])
        self.assertEqual(code, 2)
        self.assertEqual(agent.calls, 0)

    def test_banco_indisponivel_nao_impede_a_resposta(self):
        agent = FakeAgent(AgentReply("available", "resposta", model="gpt-oss:20b"))
        code, text = self.call(
            agent, ["--tipo", "teste"], db=self.dir / "pasta_inexistente" / "u.sqlite3"
        )
        self.assertEqual(code, 0)
        self.assertIn("registro não gravado", text)
        self.assertEqual(self.out.read_text(encoding="utf-8"), "resposta")

    def test_falha_do_executor_e_registrada_com_codigo_de_erro(self):
        agent = FakeAgent(AgentReply("unknown", error_code="timeout"))
        code, _ = self.call(agent, ["--tipo", "correcao"])
        self.assertEqual(code, 1)
        log = UsageLog(self.db)
        self.addCleanup(log.close)
        row = log.report()[0]
        self.assertEqual((row.model, row.kind), ("não informado", "correcao"))
        self.assertAlmostEqual(row.error_rate, 1.0)


class RelatorioUsoTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.db = Path(directory.name) / "usage.sqlite3"
        self.module = load("relatorio_uso")

    def report(self, argv):
        return run(self.module.main, argv, usage_path=self.db)

    def add_call(self):
        log = UsageLog(self.db)
        self.addCleanup(log.close)
        return log, log.record_call(
            agent="local-coding",
            model="gpt-oss:20b",
            kind="implementacao",
            duration_s=2.0,
            status="available",
            error_code=None,
            prompt_bytes=10,
            response_bytes=20,
        )

    def test_banco_vazio_diz_sem_dados(self):
        code, text = self.report([])
        self.assertEqual(code, 0)
        self.assertIn("sem dados", text)

    def test_mostra_uma_linha_por_modelo_e_tipo(self):
        self.add_call()
        code, text = self.report([])
        self.assertEqual(code, 0)
        self.assertIn("gpt-oss:20b", text)
        self.assertIn("implementacao", text)

    def test_grava_resultado_de_uma_chamada(self):
        log, call_id = self.add_call()
        code, text = self.report(
            ["--resultado", str(call_id), "--acerto-de-primeira", "S", "--correcoes", "0"]
        )
        self.assertEqual(code, 0)
        self.assertEqual(log.report()[0].evaluated, 1)

    def test_resultado_de_chamada_inexistente_falha(self):
        self.add_call()
        code, _ = self.report(
            ["--resultado", "999", "--acerto-de-primeira", "N", "--correcoes", "1"]
        )
        self.assertEqual(code, 1)


if __name__ == "__main__":
    unittest.main()
