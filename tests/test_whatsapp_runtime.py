"""Testes da montagem do runtime local da integração WhatsApp."""

import os
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
from unittest.mock import Mock, patch

from tests.test_gru_message import MESSAGE


def _event(sender: str, message_id: str, body: str) -> dict:
    """Monta um evento sintético de texto com o envelope recebido da Meta."""
    return {
        "object": "whatsapp_business_account",
        "entry": [
            {
                "changes": [
                    {
                        "value": {
                            "messages": [
                                {
                                    "from": sender,
                                    "id": message_id,
                                    "type": "text",
                                    "text": {"body": body},
                                }
                            ]
                        }
                    }
                ]
            }
        ],
    }


class RuntimeMessagesTests(unittest.TestCase):
    """Exercita webhook e serviço reais com navegador e transporte simulados."""

    def setUp(self) -> None:
        """Substitui somente as fronteiras de navegador e Cloud API."""
        from central_ia.whatsapp import WhatsAppClient
        from central_ia.whatsapp_runtime import build_application

        self.client = Mock(spec=WhatsAppClient)
        self.client.upload_document.return_value = "synthetic-media"
        self.generate = Mock(return_value=[Path("gru-1.pdf"), Path("gru-2.pdf")])
        client_patch = patch("central_ia.whatsapp_runtime.WhatsAppClient", return_value=self.client)
        generate_patch = patch("central_ia.whatsapp_runtime.generate_prepared_pdfs", self.generate)
        client_patch.start()
        self.addCleanup(client_patch.stop)
        generate_patch.start()
        self.addCleanup(generate_patch.stop)
        self.application = build_application(
            {
                "WHATSAPP_ACCESS_TOKEN": "synthetic",
                "WHATSAPP_PHONE_NUMBER_ID": "123",
                "WHATSAPP_VERIFY_TOKEN": "synthetic",
                "WHATSAPP_APP_SECRET": "synthetic-secret",
                "WHATSAPP_REVIEW_RECIPIENT": "+5511988888888",
            }
        )

    def test_repeated_request_and_confirmation_do_not_repeat_generation_or_delivery(self) -> None:
        """Reentregas antes e depois da confirmação não criam outro lote ou envio."""
        request = _event("5511999999999", "wamid.request", MESSAGE)
        confirm = _event("5511988888888", "wamid.confirm", "CONFIRMO")
        for event in (request, request, confirm, confirm, request, confirm):
            self.assertEqual(self.application.handle_post(event), (200, b"EVENT_RECEIVED"))

        self.assertEqual(self.generate.call_count, 1)
        self.assertEqual(self.client.send_document.call_count, 4)
        self.assertEqual(self.client.send_text.call_count, 3)
        recipients = [call.args[0] for call in self.client.send_document.call_args_list]
        self.assertEqual(recipients, ["+5511988888888"] * 2 + ["+5511999999999"] * 2)

    def test_distinct_message_ids_are_not_discarded(self) -> None:
        """O mesmo texto em uma nova mensagem ainda recebe resposta."""
        for message_id in ("wamid.first", "wamid.second"):
            self.application.handle_post(_event("5511999999999", message_id, "GRU"))
        self.assertEqual(self.client.send_text.call_count, 2)

    def test_concurrent_copies_generate_one_batch(self) -> None:
        """Três entregas simultâneas não disputam o estado de conferência."""
        start = Barrier(3)
        event = _event("5511999999999", "wamid.concurrent", MESSAGE)

        def deliver() -> tuple[int, bytes]:
            start.wait(timeout=5)
            return self.application.handle_post(event)

        with ThreadPoolExecutor(max_workers=3) as executor:
            futures = [executor.submit(deliver) for _ in range(3)]
            for future in futures:
                self.assertEqual(future.result(timeout=5), (200, b"EVENT_RECEIVED"))
        self.assertEqual(self.generate.call_count, 1)
        self.assertEqual(self.client.send_document.call_count, 2)
        self.assertEqual(self.client.send_text.call_count, 1)

    def test_recent_id_memory_is_bounded_and_keeps_newer_events(self) -> None:
        """Só IDs antigos podem voltar a ser processados após atingir o limite."""
        with patch("central_ia.whatsapp_runtime._MAX_RECENT_MESSAGES", 2):
            for message_id in ("a", "b", "b", "a", "c", "b", "a"):
                self.application.handle_post(_event("5511999999999", message_id, "GRU"))
        self.assertEqual(self.client.send_text.call_count, 4)

    def test_meta_error_logs_code_without_message_or_user_data(self) -> None:
        """O log identifica o código Meta sem ecoar o conteúdo da exceção."""
        from central_ia.whatsapp import WhatsAppError

        error = WhatsAppError("conteudo-privado-sintetico", api_code=190)
        self.client.send_text.side_effect = error
        with self.assertLogs("central_ia.whatsapp_runtime", level="ERROR") as captured:
            self.application.handle_post(_event("5511999999999", "wamid.error", "GRU"))
        output = " ".join(captured.output)
        self.assertIn("codigo_meta=190", output)
        self.assertNotIn("conteudo-privado", output)
        self.assertNotIn("5511999999999", output)

    def test_failed_send_is_not_retried_by_duplicate_event(self) -> None:
        """Um resultado de envio incerto não é repetido automaticamente."""
        from central_ia.whatsapp import WhatsAppError

        self.client.send_text.side_effect = WhatsAppError("Falha de transporte")
        event = _event("5511999999999", "wamid.error", "GRU")
        with self.assertLogs("central_ia.whatsapp_runtime", level="ERROR"):
            self.application.handle_post(event)
            self.application.handle_post(event)
        self.assertEqual(self.client.send_text.call_count, 1)


class DotenvTests(unittest.TestCase):
    """Garante que o arquivo local alimenta apenas variáveis ausentes."""

    def test_load_dotenv_lida_com_valores_entre_aspas_sem_substituir_ambiente(self):
        from central_ia.whatsapp_runtime import load_dotenv

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / ".env"
            path.write_text(
                'WHATSAPP_ACCESS_TOKEN="secret-value"\nWHATSAPP_PORT=8080\n# comentário\n',
                encoding="utf-8",
            )
            with patch.dict(os.environ, {"WHATSAPP_PORT": "9090"}, clear=False):
                load_dotenv(path)
                self.assertEqual(os.environ["WHATSAPP_ACCESS_TOKEN"], "secret-value")
                self.assertEqual(os.environ["WHATSAPP_PORT"], "9090")

    def test_rejeita_nome_de_variavel_inseguro(self):
        from central_ia.whatsapp_runtime import load_dotenv

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / ".env"
            path.write_text("BAD-NAME=value\n", encoding="utf-8")
            with self.assertRaises(ValueError):
                load_dotenv(path)

    def test_aceita_um_arquivo_de_configuracao_dentro_de_env(self):
        from central_ia.whatsapp_runtime import load_dotenv

        with tempfile.TemporaryDirectory() as directory:
            env_directory = Path(directory) / ".env"
            env_directory.mkdir()
            (env_directory / "wpp.txt").write_text("WHATSAPP_PORT=8081\n", encoding="utf-8")
            with patch.dict(os.environ, {}, clear=False):
                load_dotenv(env_directory)
                self.assertEqual(os.environ["WHATSAPP_PORT"], "8081")


if __name__ == "__main__":
    unittest.main()
