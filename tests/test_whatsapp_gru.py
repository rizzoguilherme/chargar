"""Testes do fluxo de conferência da GRU pelo WhatsApp."""

import unittest
from pathlib import Path

from tests.test_gru_message import MESSAGE


class GruWhatsAppServiceTests(unittest.TestCase):
    """Garante que a confirmação precede o envio ao solicitante."""

    def setUp(self):
        from central_ia.whatsapp_gru import GruWhatsAppService

        self.sent_text: list[tuple[str, str]] = []
        self.sent_documents: list[tuple[str, Path]] = []
        self.service = GruWhatsAppService(
            review_recipient="+5511988888888",
            generate_pdfs=lambda prepared: [Path("gru-1.pdf"), Path("gru-2.pdf")],
            send_text=lambda recipient, text: self.sent_text.append((recipient, text)),
            send_document=lambda recipient, path: self.sent_documents.append((recipient, path)),
        )

    def test_sends_generated_documents_only_to_reviewer_until_confirmation(self):
        self.service.handle_message("+5511999999999", MESSAGE)

        self.assertEqual(
            self.sent_documents,
            [
                ("+5511988888888", Path("gru-1.pdf")),
                ("+5511988888888", Path("gru-2.pdf")),
            ],
        )
        self.assertTrue(self.sent_text)
        self.assertNotIn(("+5511999999999", Path("gru-1.pdf")), self.sent_documents)

    def test_confirmation_sends_the_pending_documents_to_requester(self):
        self.service.handle_message("+5511999999999", MESSAGE)
        self.service.handle_message("+5511988888888", "CONFIRMO")

        self.assertIn(("+5511999999999", Path("gru-1.pdf")), self.sent_documents)
        self.assertIn(("+5511999999999", Path("gru-2.pdf")), self.sent_documents)

    def test_incomplete_message_requests_missing_fields_without_echoing_personal_data(self):
        message = "[14:45, 15/10/2026] Operador: GRU\nEmpresa Exemplo\nR$ 100,00\n"

        self.service.handle_message("+5511999999999", message)

        self.assertEqual(len(self.sent_text), 1)
        self.assertIn("CNPJ", self.sent_text[0][1])
        self.assertNotIn("Empresa Exemplo", self.sent_text[0][1])

    def test_only_configured_reviewer_can_confirm(self):
        self.service.handle_message("+5511999999999", MESSAGE)
        self.service.handle_message("+5511777777777", "CONFIRMO")

        self.assertNotIn(("+5511999999999", Path("gru-1.pdf")), self.sent_documents)

    def test_reports_sanitized_validation_reason(self):
        message = MESSAGE.replace("11.222.333/0001-81", "123")

        self.service.handle_message("+5511999999999", message)

        self.assertIn("Formato de CNPJ inválido", self.sent_text[0][1])
        self.assertNotIn("123", self.sent_text[0][1])

    def test_rejects_cnpj_with_wrong_check_digits_before_opening_the_browser(self):
        self.service._generate_pdfs = lambda prepared: self.fail("navegador não deve abrir")

        self.service.handle_message(
            "+5511999999999", MESSAGE.replace("11.222.333/0001-81", "11.222.333/0001-82")
        )

        self.assertIn("CNPJ inválido", self.sent_text[0][1])

    def test_browser_failure_gets_a_reply_instead_of_silence(self):
        def broken(prepared):
            raise RuntimeError("Falha no navegador ao gerar a GRU")

        self.service._generate_pdfs = broken

        self.service.handle_message("+5511999999999", MESSAGE)

        self.assertIn("Não foi possível preparar o PDF", self.sent_text[0][1])

    def test_reviewer_number_can_also_start_a_request(self):
        reviewer = "+5511988888888"

        self.service.handle_message(reviewer, MESSAGE)
        self.service.handle_message(reviewer, "CONFIRMO")

        self.assertIn((reviewer, Path("gru-1.pdf")), self.sent_documents)
