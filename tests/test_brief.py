"""Verificador de brief: formato, teto de tokens, sensibilidade e dados sensíveis."""

import contextlib
import importlib.util
import io
import tempfile
import unittest
from pathlib import Path

from central_ia.brief import MAX_TOKENS, check_brief, estimate_tokens

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"


def load(name):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def make_brief(
    *,
    tipo="implementacao",
    sensibilidade="sensibilidade: publica\n",
    objetivo="Somar dois números.",
    pronto="## Pronto quando\nOs testes passam.\n",
    contexto="",
):
    return (
        f"# Tarefa: soma\ntipo: {tipo}\n{sensibilidade}\n"
        f"## Objetivo\n{objetivo}\n\n## Arquivos\ncentral_ia/soma.py\n\n"
        f"{contexto}{pronto}"
    )


class BriefTest(unittest.TestCase):
    def test_brief_valido(self):
        self.assertEqual(check_brief(make_brief()), [])

    def test_sem_sensibilidade(self):
        problems = check_brief(make_brief(sensibilidade=""))
        self.assertTrue(any("sensibilidade" in p for p in problems))

    def test_sensibilidade_invalida(self):
        problems = check_brief(make_brief(sensibilidade="sensibilidade: secreta\n"))
        self.assertTrue(any("sensibilidade" in p for p in problems))

    def test_tipo_invalido(self):
        problems = check_brief(make_brief(tipo="x"))
        self.assertTrue(any("tipo" in p for p in problems))

    def test_secao_faltando(self):
        problems = check_brief(make_brief(pronto=""))
        self.assertTrue(any("Pronto quando" in p for p in problems))

    def test_acima_do_teto(self):
        problems = check_brief(make_brief(objetivo="a" * 24_004))
        self.assertTrue(any(str(MAX_TOKENS) in p for p in problems))

    def test_estimativa(self):
        self.assertEqual(estimate_tokens("abcde"), 2)
        self.assertEqual(estimate_tokens(""), 0)

    def test_script(self):
        script = load("brief")
        with tempfile.TemporaryDirectory() as tmp:
            good = Path(tmp) / "bom.md"
            good.write_text(make_brief(), encoding="utf-8")
            bad = Path(tmp) / "ruim.md"
            bad.write_text(make_brief(tipo="x"), encoding="utf-8")
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(script.main(["verificar", str(good)]), 0)
            self.assertIn("ok", out.getvalue())
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(script.main(["verificar", str(bad)]), 1)
            self.assertIn("tipo", out.getvalue())


if __name__ == "__main__":
    unittest.main()
