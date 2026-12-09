"""Testes do webhook local para a WhatsApp Cloud API."""

import hashlib
import hmac
import http.client
import json
import threading
import unittest

APP_SECRET = "".join(("synthetic", "-app-secret"))
VERIFY_TOKEN = "".join(("verify", "-me"))
BLANK = " " * 3


def _sign(body: bytes, secret: str = APP_SECRET) -> str:
    return "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


class WebhookApplicationTests(unittest.TestCase):
    """Valida o contrato independente do transporte HTTP."""

    def setUp(self):
        from central_ia.whatsapp_server import WebhookApplication

        self.received: list[tuple[str, str, str]] = []
        verify_token = "".join(("verify", "-me"))
        self.application = WebhookApplication(
            verify_token=verify_token,
            app_secret=APP_SECRET,
            on_message=self.received.extend,
        )

    def test_validates_meta_challenge(self):
        status, body = self.application.handle_get(
            {
                "hub.mode": "subscribe",
                "hub.verify_token": "verify-me",
                "hub.challenge": "challenge-123",
            }
        )

        self.assertEqual((status, body), (200, b"challenge-123"))

    def test_rejects_invalid_challenge_without_echoing_it(self):
        status, body = self.application.handle_get(
            {
                "hub.mode": "subscribe",
                "hub.verify_token": "wrong",
                "hub.challenge": "secret-challenge",
            }
        )

        self.assertEqual(status, 403)
        self.assertEqual(body, b"Forbidden")
        self.assertNotIn(b"secret-challenge", body)

    def test_dispatches_only_supported_incoming_messages(self):
        status, body = self.application.handle_post(
            {
                "object": "whatsapp_business_account",
                "entry": [
                    {
                        "changes": [
                            {
                                "value": {
                                    "messages": [
                                        {
                                            "from": "+5511999999999",
                                            "id": "wamid.1",
                                            "type": "text",
                                            "text": {"body": "dados"},
                                        }
                                    ]
                                }
                            }
                        ]
                    }
                ],
            }
        )

        self.assertEqual((status, body), (200, b"EVENT_RECEIVED"))
        self.assertEqual(self.received, [("+5511999999999", "wamid.1", "dados")])

    def test_bad_payload_is_rejected_without_dispatch(self):
        status, body = self.application.handle_post({"object": "instagram"})

        self.assertEqual((status, body), (400, b"Bad Request"))
        self.assertEqual(self.received, [])


if __name__ == "__main__":
    unittest.main()


class SignatureTests(unittest.TestCase):
    """O webhook só aceita corpo assinado com o segredo do app da Meta."""

    PAYLOAD = {
        "object": "whatsapp_business_account",
        "entry": [
            {
                "changes": [
                    {
                        "value": {
                            "messages": [
                                {
                                    "from": "5511999999999",
                                    "id": "wamid.1",
                                    "type": "text",
                                    "text": {"body": "CONFIRMO"},
                                }
                            ]
                        }
                    }
                ]
            }
        ],
    }

    def setUp(self):
        from central_ia.whatsapp_server import WebhookApplication, create_http_server

        self.received: list[tuple[str, str, str]] = []
        self.application = WebhookApplication(
            verify_token=VERIFY_TOKEN, app_secret=APP_SECRET, on_message=self.received.extend
        )
        self.body = json.dumps(self.PAYLOAD).encode()
        self.server = create_http_server("127.0.0.1", 0, self.application)
        thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 5)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def _post(self, body: bytes, signature: str | None) -> int:
        headers = {"Content-Type": "application/json"}
        if signature is not None:
            headers["X-Hub-Signature-256"] = signature
        connection = http.client.HTTPConnection("127.0.0.1", self.server.server_address[1])
        connection.request("POST", "/webhook", body=body, headers=headers)
        status = connection.getresponse().status
        connection.close()
        return status

    def test_valid_signature_dispatches_message(self):
        self.assertEqual(self._post(self.body, _sign(self.body)), 200)
        self.assertEqual(len(self.received), 1)

    def test_missing_signature_is_forbidden_without_dispatch(self):
        self.assertEqual(self._post(self.body, None), 403)
        self.assertEqual(self.received, [])

    def test_wrong_secret_is_forbidden_without_dispatch(self):
        self.assertEqual(self._post(self.body, _sign(self.body, "other-secret")), 403)
        self.assertEqual(self.received, [])

    def test_tampered_body_is_forbidden_without_dispatch(self):
        signature = _sign(self.body)
        forged = self.body.replace(b"CONFIRMO", b"REPROVAR")
        self.assertEqual(self._post(forged, signature), 403)
        self.assertEqual(self.received, [])

    def test_malformed_signature_header_is_forbidden(self):
        digest = hmac.new(APP_SECRET.encode(), self.body, hashlib.sha256).hexdigest()
        self.assertEqual(self._post(self.body, digest), 403)
        self.assertEqual(self.received, [])

    def test_signed_invalid_json_is_bad_request(self):
        garbage = b"not json"
        self.assertEqual(self._post(garbage, _sign(garbage)), 400)

    def test_app_secret_is_required(self):
        from central_ia.whatsapp_server import WebhookApplication

        with self.assertRaises(ValueError):
            WebhookApplication(
                verify_token=VERIFY_TOKEN, app_secret=BLANK, on_message=lambda m: None
            )
