"""Roteador: regras por anexo, dica, tamanho e código; troca de modelo e fallback."""

import unittest

from central_ia.router import (
    CODE,
    LONG_CONTEXT,
    SEARCH,
    SPEECH,
    SUMMARY,
    VISION,
    Request,
    classify,
    pick_model,
    route,
)


class ClassifyTests(unittest.TestCase):
    def test_attachments_decide_first(self):
        self.assertEqual(classify(Request("def f(): pass", ["tela.PNG"])), VISION)
        self.assertEqual(classify(Request("", ["boleto.pdf"])), VISION)
        self.assertEqual(classify(Request("", ["reuniao.mp3"])), SPEECH)

    def test_kind_hint(self):
        self.assertEqual(classify(Request("x", kind="title")), SUMMARY)
        self.assertEqual(classify(Request("x", kind="search")), SEARCH)

    def test_long_context_beats_code_hint(self):
        self.assertEqual(classify(Request("```py```", est_tokens=60_000)), LONG_CONTEXT)

    def test_code_hint_and_ambiguous(self):
        self.assertEqual(classify(Request("corrija o bug em util.py")), CODE)
        self.assertIsNone(classify(Request("qual a capital da França?")))


class RouteTests(unittest.TestCase):
    table = {CODE: ["grande", "medio", "pequeno"], VISION: [], SUMMARY: ["pequeno"]}

    def test_pick_keeps_loaded_within_tolerance(self):
        self.assertEqual(pick_model(["a", "b", "c"], loaded="b"), "b")
        self.assertEqual(pick_model(["a", "b", "c"], loaded="c"), "a")
        self.assertEqual(pick_model(["a", "b"], loaded=None), "a")
        self.assertIsNone(pick_model([]))

    def test_empty_table_entry_reports_missing_model(self):
        result = route(Request("", ["tela.png"]), table=self.table)
        self.assertEqual((result.capability, result.model), (VISION, None))
        self.assertIn("sem modelo", result.reason)

    def test_ambiguous_uses_fallback_then_default(self):
        ask = Request("qual a capital da França?")
        self.assertEqual(route(ask, table=self.table, fallback=lambda r: SUMMARY).model, "pequeno")
        default = route(ask, table=self.table)
        self.assertEqual((default.capability, default.reason), (CODE, "padrão"))
        self.assertEqual(default.model, "grande")

    def test_loaded_model_avoids_swap(self):
        result = route(Request("corrija o bug"), loaded="medio", table=self.table)
        self.assertEqual(result.model, "medio")


if __name__ == "__main__":
    unittest.main()
