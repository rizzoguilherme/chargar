"""Executor de OCR: prompt por tipo, corpo da chamada e tolerância a erro por imagem."""

import json
import tempfile
import unittest
from pathlib import Path

from central_ia.ocr_run import PROMPTS, build_payload, prompt_for, run

FORM = {"grupo": "A", "campos": {"CNPJ": "1"}}
TABLE = {"grupo": "B", "cabecalho": ["a"], "linhas": [["1"]]}
TEXT = {"grupo": "C", "texto": "segredo"}


class PayloadTests(unittest.TestCase):
    def test_prompt_by_kind_never_contains_expected_values(self):
        self.assertEqual(prompt_for(FORM), PROMPTS["campos"])
        self.assertEqual(prompt_for(TABLE), PROMPTS["linhas"])
        self.assertEqual(prompt_for(TEXT), PROMPTS["texto"])
        self.assertNotIn("segredo", prompt_for(TEXT))

    def test_image_comes_before_text(self):
        payload = build_payload(b"\x89PNG", "leia", "m", 100, {"top_k": 1})
        content = payload["messages"][0]["content"]
        self.assertEqual([c["type"] for c in content], ["image_url", "text"])
        self.assertTrue(content[0]["image_url"]["url"].startswith("data:image/png;base64,"))
        self.assertEqual((payload["temperature"], payload["top_k"]), (0, 1))


class RunTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        for name in ("A01", "C01"):
            (self.root / f"{name}.png").write_bytes(b"png")

    def test_writes_answers_and_survives_an_error(self):
        def fake_post(url, payload, timeout):
            if PROMPTS["texto"] in json.dumps(payload, ensure_ascii=False):
                raise OSError("falhou")
            return {
                "choices": [{"message": {"content": '{"campos": {}}'}}],
                "usage": {"completion_tokens": 7},
            }

        out = self.root / "saida"
        report = run({"A01": FORM, "C01": TEXT}, self.root, out, "http://x/v1", "m", post=fake_post)
        self.assertEqual((out / "A01.txt").read_text(encoding="utf-8"), '{"campos": {}}')
        self.assertEqual(report["A01"]["tokens_saida"], 7)
        self.assertIn("falhou", report["C01"]["erro"])
        self.assertEqual((out / "C01.txt").read_text(encoding="utf-8"), "")
        self.assertTrue((out / "tempos.json").exists())


if __name__ == "__main__":
    unittest.main()
