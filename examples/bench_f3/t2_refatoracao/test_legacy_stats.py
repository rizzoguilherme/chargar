"""Testes de `legacy_stats`: o comportamento que a refatoração precisa preservar."""

import unittest

from examples.bench_f3.t2_refatoracao.legacy_stats import describe, mean, median, normalize


class LegacyStatsTest(unittest.TestCase):
    """Casos de `mean`, `median`, `normalize` e `describe`."""

    def test_mean(self) -> None:
        """Média de valores."""
        self.assertEqual(mean([1, 2, 3, 4]), 2.5)

    def test_median_impar(self) -> None:
        """Mediana com quantidade ímpar."""
        self.assertEqual(median([5, 1, 3]), 3)

    def test_median_par(self) -> None:
        """Mediana com quantidade par é a média dos dois centrais."""
        self.assertEqual(median([4, 1, 3, 2]), 2.5)

    def test_normalize(self) -> None:
        """Escala para o intervalo de 0 a 1."""
        self.assertEqual(normalize([2, 4, 6]), [0.0, 0.5, 1.0])

    def test_normalize_constante(self) -> None:
        """Valores iguais viram zeros."""
        self.assertEqual(normalize([7, 7]), [0.0, 0.0])

    def test_listas_vazias(self) -> None:
        """Lista vazia levanta ValueError em todas as funções."""
        for func in (mean, median, normalize, describe):
            with self.assertRaises(ValueError):
                func([])

    def test_describe(self) -> None:
        """Resume média, mediana, mínimo e máximo."""
        self.assertEqual(
            describe([1, 2, 3]),
            {"mean": 2.0, "median": 2, "min": 1, "max": 3},
        )

    def test_entrada_nao_alterada(self) -> None:
        """A mediana não reordena a lista original."""
        values = [3, 1, 2]
        median(values)
        self.assertEqual(values, [3, 1, 2])


if __name__ == "__main__":
    unittest.main()
