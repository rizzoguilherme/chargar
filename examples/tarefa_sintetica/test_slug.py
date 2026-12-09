"""Testes de `slugify`, a tarefa sintética que o executor local implementa."""

import unittest

from examples.tarefa_sintetica.slug import slugify


class SlugifyTest(unittest.TestCase):
    """Casos de `slugify`."""

    def test_acentos_e_espaco(self) -> None:
        """Remove acentos e troca o espaço por hífen."""
        self.assertEqual(slugify("Olá Mundo"), "ola-mundo")

    def test_espacos_repetidos_e_pontas(self) -> None:
        """Colapsa separadores repetidos e apara as pontas."""
        self.assertEqual(slugify("  a  b "), "a-b")

    def test_vazio(self) -> None:
        """Texto vazio continua vazio."""
        self.assertEqual(slugify(""), "")

    def test_hifens_nas_pontas(self) -> None:
        """Hífens nas pontas somem."""
        self.assertEqual(slugify("--x--"), "x")

    def test_nao_string(self) -> None:
        """Entrada que não é string levanta TypeError."""
        with self.assertRaises(TypeError):
            slugify(1)  # type: ignore[arg-type]


if __name__ == "__main__":
    unittest.main()
