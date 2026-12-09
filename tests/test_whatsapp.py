"""Testes do contrato local de entrada e saída do WhatsApp Cloud API."""

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock


class WhatsAppWebhookTests(unittest.TestCase):
    """Verifica o parsing seguro de eventos recebidos da Meta."""

    def test_extracts_text_message_and_ignores_statuses(self):
        from central_ia.whatsapp import extract_incoming_messages

        payload = {
            "object": "whatsapp_business_account",
            "entry": [
                {
                    "changes": [
                        {
                            "value": {
                                "messages": [
                                    {
                                        "from": "+5511999999999",
                                        "id": "wamid.test",
                                        "type": "text",
                                        "text": {"body": "GRU"},
                                    }
                                ],
                                "statuses": [{"id": "wamid.status"}],
                            }
                        }
                    ]
                }
            ],
        }

        self.assertEqual(
            extract_incoming_messages(payload),
            [("+5511999999999", "wamid.test", "GRU")],
        )

    def test_normalizes_meta_sender_without_plus_prefix(self):
        from central_ia.whatsapp import extract_incoming_messages

        payload = {
            "object": "whatsapp_business_account",
            "entry": [
                {
                    "changes": [
                        {
                            "value": {
                                "messages": [
                                    {
                                        "from": "5511999999999",
                                        "id": "wamid.meta",
                                        "type": "text",
                                        "text": {"body": "GRU"},
                                    }
                                ]
                            }
                        }
                    ]
                }
            ],
        }

        self.assertEqual(
            extract_incoming_messages(payload),
            [("+5511999999999", "wamid.meta", "GRU")],
        )

    def test_verifies_subscription_challenge_with_exact_token(self):
        from central_ia.whatsapp import verify_webhook_challenge

        self.assertEqual(
            verify_webhook_challenge("subscribe", "secret", "123", "secret"),
            "123",
        )
        with self.assertRaises(ValueError):
            verify_webhook_challenge("subscribe", "wrong", "123", "secret")


class WhatsAppClientTests(unittest.TestCase):
    """Verifica o contrato HTTP sem fazer chamadas externas."""

    def test_meta_error_preserves_only_a_valid_numeric_code(self) -> None:
        """Permite diagnosticar recusas sem carregar mensagens externas no erro."""
        from central_ia.whatsapp import WhatsAppClient, WhatsAppConfig, WhatsAppError

        for code, expected in ((190, 190), (True, None), ("190", None), (-1, None), (2**31, None)):
            with self.subTest(code=code):
                response = Mock()
                response.read.return_value = json.dumps(
                    {"error": {"code": code, "message": "conteudo-privado-sintetico"}}
                ).encode()
                client = WhatsAppClient(
                    WhatsAppConfig("synthetic", "123"), opener=Mock(return_value=response)
                )
                with self.assertRaises(WhatsAppError) as caught:
                    client.send_text("+5511999999999", "teste")
                self.assertEqual(getattr(caught.exception, "api_code", None), expected)
                self.assertNotIn("conteudo-privado", str(caught.exception))

    def test_malformed_message_result_is_a_sanitized_operational_error(self) -> None:
        """Não deixa uma resposta sem objeto de mensagem escapar como AttributeError."""
        from central_ia.whatsapp import WhatsAppClient, WhatsAppConfig, WhatsAppError

        for messages in ([None], ["conteudo-privado"], [{}], []):
            with self.subTest(messages=messages):
                response = Mock()
                response.read.return_value = json.dumps({"messages": messages}).encode()
                client = WhatsAppClient(
                    WhatsAppConfig("synthetic", "123"), opener=Mock(return_value=response)
                )
                with self.assertRaises(WhatsAppError):
                    client.send_text("+5511999999999", "teste")

    def test_send_text_uses_bearer_token_without_exposing_it_in_errors(self):
        from central_ia.whatsapp import WhatsAppClient, WhatsAppConfig

        response = Mock()
        response.read.return_value = json.dumps({"messages": [{"id": "wamid.out"}]}).encode()
        response.__enter__ = Mock(return_value=response)
        response.__exit__ = Mock(return_value=None)
        opener = Mock(return_value=response)
        client = WhatsAppClient(WhatsAppConfig("secret-token", "123456789", "v26.0"), opener=opener)

        self.assertEqual(client.send_text("+5511999999999", "olá"), "wamid.out")
        request = opener.call_args.args[0]
        self.assertEqual(request.get_header("Authorization"), "Bearer secret-token")
        self.assertNotIn("secret-token", str(request.data))

    def test_upload_document_rejects_files_above_cloud_limit(self):
        from central_ia.whatsapp import WhatsAppClient, WhatsAppConfig, WhatsAppError

        with TemporaryDirectory() as directory:
            path = Path(directory) / "large.pdf"
            with path.open("wb") as stream:
                stream.truncate(16 * 1024 * 1024 + 1)
            client = WhatsAppClient(WhatsAppConfig("token", "123456789", "v26.0"))
            with self.assertRaises(WhatsAppError):
                client.upload_document(path)
