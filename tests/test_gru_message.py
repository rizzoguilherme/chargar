"""Extração de mensagens fictícias sem misturar aluguel, utilidades ou datas."""

import unittest

from central_ia.gru_message import parse_gru_message


MESSAGE = """[14:45, 15/10/2026] Operador: Barbearia
Água: R$ 75,50
Luz: R$ 29,97
[14:45, 15/10/2026] Operador: Cantina
Água: R$ 82,04
Luz: R$ 32,56
[14:45, 15/10/2026] Operador: GRU só aluguel 10
Enviar com 10d antecedência
GRU da Cantina
Empresa Exemplo Cantina
CNPJ: 11.222.333/0001-81
R$ 100,00

GRU barbearia
Empresa. Exemplo Barbearia
CNPJ: 11222333000181
R$ 200,00
"""


class GruMessageTests(unittest.TestCase):
    def test_extrai_duas_empresas_sem_somar_agua_luz(self):
        requests = parse_gru_message(MESSAGE)
        self.assertEqual(len(requests), 2)
        self.assertEqual([item["principal"] for item in requests], ["100,00", "200,00"])
        self.assertEqual(requests[0]["company"], "Exemplo Cantina")
        self.assertEqual(requests[1]["company"], "Exemplo Barbearia")
        self.assertEqual(requests[1]["message_date"], "2026-10-15")
        self.assertEqual(set(requests[0]), {"company", "cnpj", "principal", "message_date"})

    def test_cada_bloco_preserva_a_data_da_sua_mensagem(self):
        text = (
            MESSAGE
            + """[09:00, 21/12/2026] Operador: Empresa Exemplo Seguinte
CNPJ: 11222333000181
R$ 300,00
"""
        )
        self.assertEqual(parse_gru_message(text)[2]["message_date"], "2026-12-21")

    def test_empresa_incompleta_nao_e_descartada(self):
        with self.assertRaises(ValueError):
            parse_gru_message(MESSAGE + "Empresa Incompleta")

    def test_valor_extra_desconhecido_nao_e_silenciosamente_ignorado(self):
        with self.assertRaises(ValueError):
            parse_gru_message(MESSAGE + "Multa: R$ 10,00")

    def test_cabecalho_malformado_nao_reutiliza_data_anterior(self):
        with self.assertRaises(ValueError):
            parse_gru_message(MESSAGE + "[09:00, 16-10-2026] Operador: outra mensagem")

    def test_sem_data_explicita_nao_usa_data_atual(self):
        with self.assertRaises(ValueError):
            parse_gru_message("Empresa Exemplo\nCNPJ: 11222333000181\nR$ 100,00")

    def test_duas_cobrancas_ou_cnpjs_no_mesmo_bloco_sao_ambiguos(self):
        for line in ("R$ 300,00", "CNPJ: 11222333000181"):
            with self.subTest(line=line), self.assertRaises(ValueError):
                parse_gru_message(MESSAGE + line)

    def test_troca_de_data_no_meio_do_bloco_nao_mistura_dados(self):
        text = """[10:00, 15/10/2026] Operador: Empresa Exemplo
[10:00, 16/10/2026] Operador: CNPJ: 11222333000181
R$ 100,00"""
        with self.assertRaises(ValueError):
            parse_gru_message(text)

    def test_bloco_nao_atravessa_mensagens_do_mesmo_dia(self):
        text = """[10:00, 15/10/2026] Operador: Empresa Exemplo A
CNPJ: 11222333000181
[10:05, 15/10/2026] Outro: R$ 200,00"""
        with self.assertRaises(ValueError):
            parse_gru_message(text)

    def test_erro_de_data_nao_reflete_conteudo_da_mensagem(self):
        with self.assertRaises(ValueError) as error:
            parse_gru_message(MESSAGE.replace("15/10/2026", "32/10/2026"))
        self.assertNotIn("Operador", str(error.exception))

    def test_entrada_vazia_grande_ou_sem_empresas_e_recusada(self):
        for text in ("", "x" * 32769, "Água: R$ 10,00"):
            with self.subTest(size=len(text)), self.assertRaises(ValueError):
                parse_gru_message(text)
