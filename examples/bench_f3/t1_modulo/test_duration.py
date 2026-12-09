"""Testes de `parse_duration`, a tarefa t1 do benchmark F3."""

import unittest

from examples.bench_f3.t1_modulo.duration import parse_duration


class ParseDurationTest(unittest.TestCase):
    """Casos de `parse_duration`."""

    def test_horas_e_minutos(self) -> None:
        """Soma horas e minutos."""
        self.assertEqual(parse_duration("1h30m"), 5400)

    def test_segundos(self) -> None:
        """Só segundos."""
        self.assertEqual(parse_duration("45s"), 45)

    def test_dias(self) -> None:
        """Dias valem 86400 segundos."""
        self.assertEqual(parse_duration("2d"), 172800)

    def test_com_espacos(self) -> None:
        """Aceita espaços entre as partes."""
        self.assertEqual(parse_duration("1h 5m 3s"), 3903)

    def test_minutos_acima_de_60(self) -> None:
        """Não normaliza: 90 minutos são 5400 segundos."""
        self.assertEqual(parse_duration("90m"), 5400)

    def test_zero(self) -> None:
        """Zero segundos é válido."""
        self.assertEqual(parse_duration("0s"), 0)

    def test_vazio(self) -> None:
        """Texto vazio é inválido."""
        with self.assertRaises(ValueError):
            parse_duration("")

    def test_unidade_desconhecida(self) -> None:
        """Unidade fora de d, h, m, s é inválida."""
        with self.assertRaises(ValueError):
            parse_duration("5x")

    def test_negativo(self) -> None:
        """Valor negativo é inválido."""
        with self.assertRaises(ValueError):
            parse_duration("-1s")

    def test_numero_sem_unidade(self) -> None:
        """Número sem unidade é inválido."""
        with self.assertRaises(ValueError):
            parse_duration("1h30")

    def test_nao_string(self) -> None:
        """Entrada que não seja string levanta TypeError."""
        with self.assertRaises(TypeError):
            parse_duration(90)  # type: ignore[arg-type]


if __name__ == "__main__":
    unittest.main()
