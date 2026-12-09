"""Piloto LangGraph: validação, datas e interrupção real para conferência humana."""

import importlib.util
import unittest
from uuid import uuid4


@unittest.skipUnless(importlib.util.find_spec("langgraph"), "LangGraph no ambiente do piloto")
class GruFlowTests(unittest.TestCase):
    def test_mensagem_passada_pelo_grafo_chega_a_conferencia(self):
        from central_ia.gru_flow import build_gru_flow
        from tests.test_gru_message import MESSAGE

        graph = build_gru_flow(from_message=True)
        result = graph.invoke({"message": MESSAGE}, self.config)
        self.assertIn("__interrupt__", result)
        self.assertEqual([r["principal"] for r in result["prepared"]], ["100.00", "200.00"])
        self.assertEqual(result["prepared"][0]["due_date"], "26/10/2026")

    def test_preenchimento_so_roda_depois_de_aprovado(self):
        from langgraph.types import Command

        from central_ia.gru_flow import build_gru_flow

        for approve, expected_calls, status in ((True, 1, "filled"), (False, 0, "rejected")):
            calls = []
            graph = build_gru_flow(fill=calls.append)
            config = {"configurable": {"thread_id": str(uuid4())}}
            graph.invoke({"requests": [self.request]}, config)
            self.assertEqual(calls, [])
            result = graph.invoke(Command(resume=approve), config)
            self.assertEqual(len(calls), expected_calls)
            self.assertEqual(result["status"], status)

    def setUp(self):
        from central_ia.gru_flow import build_gru_flow

        self.graph = build_gru_flow()
        self.config = {"configurable": {"thread_id": str(uuid4())}}
        self.request = {
            "company": "Empresa Exemplo",
            "cnpj": "11222333000181",
            "principal": "3.313,00",
            "message_date": "2026-10-15",
        }

    def test_calcula_e_pausa_sem_aprovacao_automatica(self):
        result = self.graph.invoke({"requests": [self.request]}, self.config)
        self.assertIn("__interrupt__", result)
        item = result["prepared"][0]
        self.assertEqual(item["competence"], "10/2026")
        self.assertEqual(item["due_date"], "26/10/2026")
        self.assertEqual(item["principal"], "3313.00")
        self.assertEqual(item["service"], "033325")
        self.assertEqual(item["ug"], "160777")
        self.assertIsNone(result.get("approved"))

    def test_novo_lote_no_mesmo_thread_nao_herda_aprovacao(self):
        from langgraph.types import Command

        self.graph.invoke({"requests": [self.request]}, self.config)
        self.graph.invoke(Command(resume=True), self.config)
        result = self.graph.invoke(
            {"requests": [self.request | {"principal": "200,00"}]}, self.config
        )
        self.assertIn("__interrupt__", result)
        self.assertIsNone(result.get("approved"))
        self.assertEqual(result["status"], "awaiting_review")

    def test_conferencia_pode_aprovar_ou_recusar_sem_emitir(self):
        from langgraph.types import Command

        for decision in (True, False):
            config = {"configurable": {"thread_id": str(uuid4())}}
            self.graph.invoke({"requests": [self.request]}, config)
            result = self.graph.invoke(Command(resume=decision), config)
            self.assertEqual(result["approved"], decision)
            self.assertEqual(result["status"], "reviewed" if decision else "rejected")

    def test_agua_luz_nao_podem_entrar_como_campos_extras(self):
        self.request["water"] = "75,50"
        with self.assertRaises(ValueError):
            self.graph.invoke({"requests": [self.request]}, self.config)

    def test_valor_invalido_e_cnpj_invalido_sao_recusados(self):
        for field, value in (
            ("principal", "-1,00"),
            ("principal", "NaN"),
            ("cnpj", "123"),
            ("cnpj", "11222333000182"),  # formato certo, dígito verificador errado
            ("cnpj", "00000000000000"),
            ("message_date", "15/10/2026"),
        ):
            request = self.request | {field: value}
            with self.subTest(field=field), self.assertRaises(ValueError):
                self.graph.invoke(
                    {"requests": [request]}, {"configurable": {"thread_id": str(uuid4())}}
                )

    def test_aprovacao_textual_nao_e_aceita_como_booleano(self):
        from langgraph.types import Command

        self.graph.invoke({"requests": [self.request]}, self.config)
        with self.assertRaises(ValueError):
            self.graph.invoke(Command(resume="sim"), self.config)
