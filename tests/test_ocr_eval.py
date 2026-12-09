"""Corretor de OCR: CER, formulário, tabela, texto, respostas ausentes e critério."""

import json
import tempfile
import unittest
from pathlib import Path

from central_ia.ocr_eval import cer, evaluate, parse_answer, score_item, verdict

FORM = {"grupo": "A", "campos": {"CNPJ": "32.768.106/9555-39", "Valor": "R$ 6.943,27"}}
TABLE = {"grupo": "B", "cabecalho": ["Data", "Valor"], "linhas": [["01/01/2026", "R$ 1,00"]]}
TEXT = {"grupo": "C", "texto": "recolheu R$ 10,00"}


class MetricTests(unittest.TestCase):
    def test_cer(self):
        self.assertEqual(cer("abcd", "abcd"), 0.0)
        self.assertEqual(cer("abcd", "abxd"), 0.25)
        self.assertEqual(cer("ab", ""), 1.0)

    def test_parse_answer_handles_fences_and_plain_text(self):
        self.assertEqual(parse_answer('```json\n{"a": 1}\n```'), {"a": 1})
        self.assertEqual(parse_answer("só texto"), "só texto")
        self.assertEqual(parse_answer("{quebrado"), "{quebrado")

    def test_form_counts_exact_wrong_and_invented(self):
        got = {"campos": {"CNPJ": "32.768.106/9555-39", "Valor": "R$ 6.943,28", "Extra": "x"}}
        self.assertEqual(score_item(FORM, got), {"itens": 2, "exatos": 1, "inventados": 1})

    def test_form_accepts_flat_json_and_ignores_extra_spaces(self):
        got = {"CNPJ": " 32.768.106/9555-39 ", "Valor": "R$  6.943,27"}
        self.assertEqual(score_item(FORM, got)["exatos"], 2)

    def test_table_by_position_with_extra_row(self):
        got = {"cabecalho": ["Data", "Valor"], "linhas": [["01/01/2026", "R$ 1,10"], ["x", "y"]]}
        self.assertEqual(score_item(TABLE, got), {"itens": 4, "exatos": 3, "inventados": 2})

    def test_text_uses_cer(self):
        result = score_item(TEXT, "recolheu R$ 10,01")
        self.assertAlmostEqual(result["cer"], 1 / 17)

    def test_missing_answer_is_all_wrong(self):
        self.assertEqual(
            score_item(FORM, None), {"itens": 2, "exatos": 0, "inventados": 0, "ausente": True}
        )


class EvaluateTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.dir = Path(directory.name)
        self.truth = {"A01": FORM, "B01": TABLE, "C01": TEXT}

    def test_perfect_answers_pass(self):
        (self.dir / "A01.json").write_text(json.dumps({"campos": FORM["campos"]}), encoding="utf-8")
        (self.dir / "B01.json").write_text(json.dumps(TABLE), encoding="utf-8")
        (self.dir / "C01.txt").write_text(TEXT["texto"], encoding="utf-8")
        groups = evaluate(self.truth, self.dir)
        self.assertTrue(verdict(groups))
        self.assertEqual(groups["C"]["cer_medio"], 0.0)

    def test_missing_files_fail_the_criterion(self):
        groups = evaluate(self.truth, self.dir)
        self.assertEqual(groups["A"]["ausentes"], 1)
        self.assertFalse(verdict(groups))

    def test_invented_field_fails_even_with_all_exact(self):
        answer = {"campos": {**FORM["campos"], "Extra": "x"}}
        (self.dir / "A01.json").write_text(json.dumps(answer), encoding="utf-8")
        (self.dir / "B01.json").write_text(json.dumps(TABLE), encoding="utf-8")
        self.assertFalse(verdict(evaluate(self.truth, self.dir)))


if __name__ == "__main__":
    unittest.main()
