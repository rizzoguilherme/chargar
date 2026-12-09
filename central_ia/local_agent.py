"""Executor OmniRoute local com limite de resposta e credencial somente no ambiente."""

import json
import os
import re
from collections.abc import Callable
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from central_ia.adapters import AgentReply
from central_ia.model_name import effective_model

_SENSITIVE = re.compile(
    r"\b\d{3}\.?\d{3}\.?\d{3}-?\d{2}\b|"
    r"\b\d{2}\.?\d{3}\.?\d{3}/?\d{4}-?\d{2}\b|"
    r"[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}|"
    r"\b(?:sk|ghp|github_pat)[_-][A-Za-z0-9_-]{12,}|"
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----|"
    r"(?i:bearer\s+\S+|(?:api[_-]?key|password|senha|token)\s*[:=]\s*\S+)"
)


class SensitiveContentError(ValueError):
    """Padrão sensível detectado; conteúdo jamais entra na mensagem de erro."""


def ensure_safe(content: str) -> None:
    """Bloqueia padrões conhecidos e a chave local; não garante detectar nomes ou segredos."""
    key = os.environ.get("CENTRAL_IA_OMNIROUTE_KEY")
    if _SENSITIVE.search(content) or (key and key in content):
        raise SensitiveContentError("Conteúdo recusado")


def _strings(data: object) -> list[str]:
    """Chaves e valores de texto já decodificados; no JSON bruto, `\\n@x.y` parece e-mail."""
    if isinstance(data, str):
        return [data]
    if isinstance(data, dict):
        return [s for key, value in data.items() for s in (*_strings(key), *_strings(value))]
    if isinstance(data, list):
        return [s for item in data for s in _strings(item)]
    return []


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(
        self, req: Request, fp: object, code: int, msg: str, headers: object, newurl: str
    ) -> None:
        return None


def _transport(request: Request, timeout: float) -> object:
    return build_opener(ProxyHandler({}), _NoRedirect()).open(request, timeout=timeout)


class LocalAgent:
    """Só envia ao combo local-coding no endpoint fixado pelo operador."""

    name = "local-coding"

    def __init__(self, transport: Callable[..., object] = _transport) -> None:
        """Permite transporte falso para testes sem rede."""
        self.transport = transport

    def invoke(self, prompt: str, timeout: float) -> AgentReply:
        """Executa uma chamada, sem retry implícito e sem registrar erros HTTP brutos."""
        key = os.environ.get("CENTRAL_IA_OMNIROUTE_KEY")
        if not key:
            return AgentReply("unavailable", error_code="missing_client_key")
        if not 0 < timeout <= 300 or len(prompt.encode("utf-8")) > 262144:
            return AgentReply("unknown", error_code="input_limit")
        try:
            ensure_safe(prompt)
            body = json.dumps(
                {
                    "model": "local-coding",
                    "messages": [{"role": "user", "content": prompt}],
                    "stream": False,
                    "max_tokens": 8192,
                }
            ).encode("utf-8")
            request = Request(
                "http://localhost:20128/v1/chat/completions",
                data=body,
                headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
                method="POST",
            )
            with self.transport(request, timeout=timeout) as response:
                raw = response.read(262145)
            if len(raw) > 262144:
                return AgentReply("unknown", error_code="response_limit")
            data = json.loads(raw.decode("utf-8"))
            ensure_safe("\n".join(_strings(data)))
            content = data["choices"][0]["message"]["content"]
            if not isinstance(content, str) or not content.strip():
                return AgentReply("unknown", error_code="empty_content")
            ensure_safe(content)
            return AgentReply("available", content, model=effective_model(data))
        except SensitiveContentError:
            return AgentReply("unknown", error_code="sensitive_content")
        except HTTPError as error:
            code = error.code
            error.close()
            status = "unavailable" if code == 401 else "limited" if code == 429 else "unknown"
            return AgentReply(
                status,
                error_code="redirect_denied"
                if 300 <= code < 400
                else f"http_{code}"
                if code in {401, 429, 500}
                else "http_error",
            )
        except TimeoutError:
            return AgentReply("unknown", error_code="timeout")
        except (URLError, OSError):
            return AgentReply("unknown", error_code="transport_error")
        except (ValueError, KeyError, IndexError, TypeError):
            return AgentReply("unknown", error_code="invalid_response")
