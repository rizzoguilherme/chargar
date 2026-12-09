"""Montagem de contexto com orçamento em bytes, prioridade fixa e filtro de segurança."""

import tempfile
import unittest
from pathlib import Path

from central_ia.context import build_context, load_rules
from central_ia.local_agent import SensitiveContentError

FAKE_ID = ".".join(["00", "000", "000"]) + "/" + "-".join(["0000", "00"])
BIG = 10**6


def make(**override):
    values = {
        "rules": "regra única",
        "objective": "fazer algo",
        "corrections": [],
        "decisions": [],
        "budget_bytes": BIG,
    }
    values.update(override)
    return build_context(**values)


def size(text):
    return len(text.encode("utf-8"))


class BuildContextTests(unittest.TestCase):
    def test_inclui_tudo_quando_cabe_na_ordem_de_prioridade(self):
        out = make(corrections=["corrigir A"], decisions=["decidi B"])
        for part in ("regra única", "fazer algo", "corrigir A", "decidi B"):
            self.assertIn(part, out)
        order = [out.index(p) for p in ("regra única", "fazer algo", "corrigir A", "decidi B")]
        self.assertEqual(order, sorted(order))

    def test_secoes_vazias_sao_omitidas(self):
        out = make()
        self.assertNotIn("Correções", out)
        self.assertNotIn("Decisões", out)

    def test_corta_decisoes_mais_antigas_primeiro(self):
        decisions = [f"decisao-{i:02d}" for i in range(50)]
        corrections = ["corrigir A", "corrigir B"]
        full = make(corrections=corrections, decisions=decisions)
        out = make(corrections=corrections, decisions=decisions, budget_bytes=size(full) - 100)
        self.assertIn("decisao-49", out)
        self.assertNotIn("decisao-00", out)
        self.assertIn("corrigir A", out)
        self.assertIn("corrigir B", out)

    def test_corta_correcoes_so_depois_de_esgotar_as_decisoes(self):
        corrections = [f"correcao-{i}" for i in range(10)]
        decisions = ["decisao-1", "decisao-2"]
        no_decisions = make(corrections=corrections)
        out = make(corrections=corrections, decisions=decisions, budget_bytes=size(no_decisions))
        self.assertNotIn("decisao", out)
        self.assertIn("correcao-0", out)
        out = make(
            corrections=corrections, decisions=decisions, budget_bytes=size(no_decisions) - 30
        )
        self.assertNotIn("decisao", out)
        self.assertNotIn("correcao-0", out)
        self.assertIn("correcao-9", out)

    def test_mantem_so_o_sufixo_mais_recente_que_cabe(self):
        decisions = ["curta1", "x" * 5000, "curta2"]
        out = make(decisions=decisions, budget_bytes=400)
        self.assertIn("curta2", out)
        self.assertNotIn("xxx", out)
        self.assertNotIn("curta1", out)

    def test_essencial_acima_do_orcamento_levanta_valueerror(self):
        with self.assertRaises(ValueError):
            make(rules="r" * 1000, budget_bytes=100)

    def test_resultado_nunca_passa_do_orcamento_em_bytes(self):
        kwargs = {
            "rules": "çãõ" * 10,
            "corrections": ["ação " * 8] * 6,
            "decisions": ["decisão " * 8] * 20,
        }
        essential = size(make(rules=kwargs["rules"]))
        for budget in range(essential, essential + 1500, 37):
            self.assertLessEqual(size(make(budget_bytes=budget, **kwargs)), budget)

    def test_conteudo_sensivel_e_recusado(self):
        with self.assertRaises(SensitiveContentError):
            make(objective="pagar " + FAKE_ID)
        with self.assertRaises(SensitiveContentError):
            make(decisions=["cliente " + FAKE_ID])


class LoadRulesTests(unittest.TestCase):
    def test_le_as_skills_do_repositorio_em_ordem_alfabetica(self):
        text = load_rules(Path(__file__).resolve().parent.parent / "skills")
        self.assertIn("secure-coding", text)
        self.assertLess(text.index("code-review"), text.index("secure-coding"))

    def test_pasta_vazia_ou_inexistente_devolve_texto_vazio(self):
        with tempfile.TemporaryDirectory() as directory:
            self.assertEqual(load_rules(Path(directory)), "")
            self.assertEqual(load_rules(Path(directory) / "nao_existe"), "")

    def test_ignora_pastas_sem_skill_md(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "vazia").mkdir()
            (root / "boa").mkdir()
            (root / "boa" / "SKILL.md").write_text("conteúdo da boa", encoding="utf-8")
            text = load_rules(root)
        self.assertIn("conteúdo da boa", text)
        self.assertNotIn("vazia", text)


if __name__ == "__main__":
    unittest.main()
