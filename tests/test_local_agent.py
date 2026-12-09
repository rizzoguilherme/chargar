"""API local com transporte injetável e sem vazamento de conteúdo sensível."""

import io
import json
import os
import unittest
from unittest.mock import patch
from urllib.error import HTTPError, URLError

from central_ia.local_agent import LocalAgent, SensitiveContentError, ensure_safe


class LocalTests(unittest.TestCase):
    def test_unicode_escapado_nao_devolve_dado_sensivel(self):
        encoded = "".join("\\u%04x" % ord(char) for char in "CPF 000.000.000-00")
        raw = ('{"choices":[{"message":{"content":"' + encoded + '"}}]}').encode()

        def transport(request, timeout):
            return io.BytesIO(raw)

        with patch.dict(os.environ, {"CENTRAL_IA_OMNIROUTE_KEY": "synthetic"}):
            reply = LocalAgent(transport).invoke("Teste", 30)
        self.assertIsNone(reply.content)
        self.assertEqual(reply.error_code, "sensitive_content")

    def test_decorador_apos_quebra_de_linha_nao_e_email(self):
        code = '"""Módulo."""\n\n\n@dataclasses.dataclass(frozen=True)\nclass A:\n    x: int\n'
        raw = json.dumps({"choices": [{"message": {"content": code}}]}).encode()

        def transport(request, timeout):
            return io.BytesIO(raw)

        with patch.dict(os.environ, {"CENTRAL_IA_OMNIROUTE_KEY": "synthetic"}):
            reply = LocalAgent(transport).invoke("Teste", 30)
        self.assertEqual((reply.status, reply.content), ("available", code))

    def test_dado_sensivel_em_outro_campo_da_resposta(self):
        raw = json.dumps(
            {"choices": [{"message": {"content": "OK", "reasoning": "CPF 000.000.000-00"}}]}
        ).encode()

        def transport(request, timeout):
            return io.BytesIO(raw)

        with patch.dict(os.environ, {"CENTRAL_IA_OMNIROUTE_KEY": "synthetic"}):
            reply = LocalAgent(transport).invoke("Teste", 30)
        self.assertEqual(reply.error_code, "sensitive_content")

    def test_modelo_efetivo_vem_da_resposta_e_nome_suspeito_e_descartado(self):
        cases = (
            ('"model":"ollama-local/gpt-oss:20b",', "ollama-local/gpt-oss:20b"),
            ("", None),
            ('"model":"nome estranho; rm",', None),
        )
        for field, expected in cases:
            raw = ("{" + field + '"choices":[{"message":{"content":"OK"}}]}').encode()

            def transport(request, timeout, raw=raw):
                return io.BytesIO(raw)

            with patch.dict(os.environ, {"CENTRAL_IA_OMNIROUTE_KEY": "synthetic"}):
                reply = LocalAgent(transport).invoke("Diga OK", 30)
            self.assertEqual(reply.status, "available")
            self.assertEqual(reply.model, expected)

    def test_chave_ausente(self):
        with patch.dict(os.environ, {}, clear=True):
            reply = LocalAgent().invoke("Diga OK", 30)
        self.assertEqual(reply.status, "unavailable")
        self.assertEqual(reply.error_code, "missing_client_key")

    def test_resposta_e_endpoint_fixos(self):
        requests = []

        def transport(request, timeout):
            requests.append((request, timeout))
            return io.BytesIO(b'{"choices":[{"message":{"content":"OK"}}]}')

        with patch.dict(os.environ, {"CENTRAL_IA_OMNIROUTE_KEY": "synthetic"}):
            reply = LocalAgent(transport).invoke("Diga OK", 30)
        self.assertEqual(reply.content, "OK")
        request, timeout = requests[0]
        self.assertEqual(request.full_url, "http://localhost:20128/v1/chat/completions")
        self.assertEqual(timeout, 30)
        self.assertEqual(json.loads(request.data)["model"], "local-coding")

    def test_falhas_sanitizadas(self):
        for result, status, code in [
            (b"{}", "unknown", "invalid_response"),
            (b'{"choices":[{"message":{"content":""}}]}', "unknown", "empty_content"),
            (b"x" * 262145, "unknown", "response_limit"),
            (b"not json", "unknown", "invalid_response"),
            (HTTPError("http://localhost", 401, "synthetic", {}, None), "unavailable", "http_401"),
            (HTTPError("http://localhost", 429, "synthetic", {}, None), "limited", "http_429"),
            (HTTPError("http://localhost", 500, "synthetic", {}, None), "unknown", "http_500"),
            (
                HTTPError("http://localhost", 302, "synthetic", {}, None),
                "unknown",
                "redirect_denied",
            ),
            (URLError("synthetic"), "unknown", "transport_error"),
            (TimeoutError(), "unknown", "timeout"),
        ]:

            def transport(request, timeout, result=result):
                if isinstance(result, Exception):
                    raise result
                return io.BytesIO(result)

            with (
                self.subTest(code=code),
                patch.dict(os.environ, {"CENTRAL_IA_OMNIROUTE_KEY": "synthetic"}),
            ):
                reply = LocalAgent(transport).invoke("Teste", 30)
                self.assertEqual((reply.status, reply.error_code), (status, code))
                self.assertIsNone(reply.content)

    def test_recusa_conteudo_antes_do_envio_e_apos_resposta(self):
        with self.assertRaises(SensitiveContentError):
            ensure_safe("CPF 000.000.000-00")
        with self.assertRaises(SensitiveContentError):
            ensure_safe("CNPJ 00.000.000/0000-00")
        with self.assertRaises(SensitiveContentError):
            ensure_safe("contato usuario@example.invalid")
        with patch.dict(os.environ, {"CENTRAL_IA_OMNIROUTE_KEY": "synthetic"}):

            def never(request, timeout):
                self.fail("Conteúdo sensível foi enviado")

            reply = LocalAgent(never).invoke("CPF 000.000.000-00", 30)
            self.assertEqual(reply.error_code, "sensitive_content")

            def reflected(request, timeout):
                return io.BytesIO(b'{"choices":[{"message":{"content":"synthetic"}}]}')

            reply = LocalAgent(reflected).invoke("Teste", 30)
            self.assertEqual(reply.error_code, "sensitive_content")
