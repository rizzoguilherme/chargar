"""Aceitação protegida; carregar somente em sandbox validada ou com fixture confiável."""

import unittest


class TransformContract(unittest.TestCase):
    """Contrato independente da proposta do executor."""

    transform = None

    def test_espacos(self) -> None:
        """Normaliza separadores e bordas, preservando palavras."""
        for source, expected in [
            ("", ""),
            ("   ", ""),
            ("  um\t dois\ntrês  ", "um dois três"),
            ("já normal", "já normal"),
        ]:
            with self.subTest(source=source):
                self.assertEqual(self.transform(source), expected)

    def test_tipo(self) -> None:
        """Recusa valores que não sejam string."""
        for value in (None, 42, [], b"texto"):
            with self.subTest(value=type(value).__name__), self.assertRaises(TypeError):
                self.transform(value)
