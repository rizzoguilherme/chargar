"""Regras de competência e vencimento confirmadas pelo operador."""

import unittest
from datetime import date

from central_ia.gru_dates import calculate_dates


class GruDateTests(unittest.TestCase):
    def test_ate_dia_20_competencia_e_mes_da_mensagem(self):
        self.assertEqual(calculate_dates(date(2026, 10, 20)).competence, "10/2026")

    def test_a_partir_dia_21_competencia_e_proximo_mes(self):
        self.assertEqual(calculate_dates(date(2026, 10, 21)).competence, "11/2026")

    def test_competencia_dezembro_passa_para_janeiro(self):
        self.assertEqual(calculate_dates(date(2026, 12, 21)).competence, "01/2027")

    def test_exemplo_confirmado_domingo_passa_para_segunda(self):
        result = calculate_dates(date(2026, 10, 15))
        self.assertEqual(result.competence, "10/2026")
        self.assertEqual(result.due_date, date(2026, 10, 26))

    def test_sabado_passa_para_segunda(self):
        self.assertEqual(calculate_dates(date(2026, 10, 14)).due_date, date(2026, 10, 26))

    def test_dia_de_semana_nao_recebe_ajuste(self):
        self.assertEqual(calculate_dates(date(2026, 10, 13)).due_date, date(2026, 10, 23))

    def test_dez_dias_corridos_atravessam_fevereiro_bissexto(self):
        self.assertEqual(calculate_dates(date(2028, 2, 20)).due_date, date(2028, 3, 1))

    def test_entrada_invalida_nao_e_interpretada_automaticamente(self):
        with self.assertRaises(TypeError):
            calculate_dates("15/10/2026")
