"""Nome do modelo efetivo extraído da resposta do OmniRoute, sem confiar no conteúdo."""

import unittest

from central_ia.model_name import effective_model


class EffectiveModelTests(unittest.TestCase):
    def test_nome_valido_e_devolvido_como_veio(self):
        for name in ("gpt-oss:20b", "ollama-local/gpt-oss:20b", "qwen3-coder:30b", "a" * 100):
            self.assertEqual(effective_model({"model": name, "choices": []}), name)

    def test_entrada_que_nao_e_dicionario_ou_sem_campo_devolve_none(self):
        for data in (None, [], "gpt-oss", 42, {}, {"choices": []}):
            self.assertIsNone(effective_model(data))

    def test_campo_que_nao_e_texto_devolve_none(self):
        for value in (None, 123, ["gpt-oss"], {"nome": "x"}, True):
            self.assertIsNone(effective_model({"model": value}))

    def test_nome_suspeito_devolve_none(self):
        suspicious = (
            "",
            "gpt oss",
            "gpt\noss",
            "gpt-oss\x00",
            "../etc/passwd",
            "-flag",
            "a" * 101,
            "modelo; rm -rf /",
            "ação",
        )
        for name in suspicious:
            self.assertIsNone(effective_model({"model": name}), name)

    def test_nunca_levanta_excecao(self):
        class Estranho(dict):
            def get(self, key, default=None):
                raise RuntimeError("falha")

        self.assertIsNone(effective_model(Estranho()))


if __name__ == "__main__":
    unittest.main()
