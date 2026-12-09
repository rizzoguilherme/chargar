"""Envio de mensagens WhatsApp via ponte local WAHA (MCP `casa`).

Roda no MCP `casa` do PC e só fala com `127.0.0.1` / `localhost` (porta padrão 8089).
O nome `whatsapp_enviar` entra automaticamente no `write_gate` (cartão 👍/👎 no Telegram),
garantindo aprovação humana com destinatário e texto exato antes do envio.
"""

from __future__ import annotations

import http.client
import json
import logging
import os
import re
import urllib.parse
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

from central_ia.mcp_http_server import Tool

_LOGGER = logging.getLogger(__name__)
MAX_MESSAGE_CHARS = 4000
_PHONE = re.compile(r"^\+?[1-9][0-9]{10,14}$")
_SESSION = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,49}$")
_DEFAULT_URL = "http://127.0.0.1:8089"
_DEFAULT_SESSION = "default"
_HTTP_TIMEOUT_S = 15


def _post_json(url: str, api_key: str, payload: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    """POST JSON apenas em loopback (`127.0.0.1` ou `localhost`)."""
    parts = urllib.parse.urlsplit(url)
    if parts.scheme != "http" or parts.hostname not in {"127.0.0.1", "localhost"}:
        raise ValueError("WAHA só por http em loopback")
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    conn = http.client.HTTPConnection(parts.hostname, parts.port or 80, timeout=_HTTP_TIMEOUT_S)
    try:
        conn.request(
            "POST",
            parts.path or "/",
            body=body,
            headers={
                "Content-Type": "application/json",
                "X-Api-Key": api_key,
                "Content-Length": str(len(body)),
            },
        )
        resp = conn.getresponse()
        raw = resp.read().decode("utf-8", errors="replace")
        try:
            parsed = json.loads(raw) if raw.strip() else {}
        except ValueError:
            parsed = {}
        return resp.status, parsed if isinstance(parsed, dict) else {}
    finally:
        conn.close()


class WhatsAppPonteTools:
    """Ferramenta `whatsapp_enviar` com fronteira injetável (`post`) para testes."""

    def __init__(
        self,
        base_url: str,
        session: str,
        api_key: str,
        *,
        post: Callable[[str, str, dict[str, Any]], tuple[int, dict[str, Any]]] = _post_json,
    ) -> None:
        """Valida URL em loopback, nome da sessão e chave do WAHA."""
        parts = urllib.parse.urlsplit(base_url.strip())
        if parts.scheme != "http" or parts.hostname not in {"127.0.0.1", "localhost"}:
            raise ValueError("WAHA_URL deve ser http em 127.0.0.1 ou localhost")
        if not _SESSION.fullmatch(session.strip()):
            raise ValueError("WAHA_SESSION inválida")
        if len(api_key.strip()) < 16:
            raise ValueError("WAHA_API_KEY deve ter ao menos 16 caracteres")
        self._base_url = base_url.strip().rstrip("/")
        self._session = session.strip()
        self._api_key = api_key.strip()
        self._post = post

    def tools(self) -> dict[str, Tool]:
        """Catálogo para o servidor MCP `casa`."""
        texto = {"type": "string"}
        return {
            "whatsapp_enviar": Tool(
                "whatsapp_enviar",
                "Envia mensagem de texto no WhatsApp (chip dedicado). Informe `numero` "
                "(com DDI+DDD, ex.: 5511999998888) e `mensagem`. Exige cartão.",
                {
                    "type": "object",
                    "properties": {"numero": texto, "mensagem": texto},
                    "required": ["numero", "mensagem"],
                },
                self.enviar,
            )
        }

    def enviar(self, arguments: dict[str, Any]) -> str:
        """Valida destinatário e texto e envia via WAHA local."""
        raw_numero = arguments.get("numero")
        mensagem = arguments.get("mensagem")
        if not isinstance(raw_numero, str):
            return "Recusado: informe `numero` com DDI e DDD (ex.: 5511999998888)."
        numero = re.sub(r"[\s().-]", "", raw_numero.strip()).lstrip("+")
        if not _PHONE.fullmatch(numero):
            return "Recusado: número inválido (use DDI + DDD + número, ex.: 5511999998888)."
        if not isinstance(mensagem, str) or not mensagem.strip():
            return "Recusado: informe a `mensagem`."
        if len(mensagem) > MAX_MESSAGE_CHARS:
            return f"Recusado: mensagem acima de {MAX_MESSAGE_CHARS} caracteres."
        url = f"{self._base_url}/api/sendText"
        payload = {"session": self._session, "chatId": f"{numero}@c.us", "text": mensagem.strip()}
        try:
            status, data = self._post(url, self._api_key, payload)
        except OSError:
            return "Não consegui falar com a ponte do WhatsApp (WAHA parado?)."
        if status not in {200, 201}:
            _LOGGER.warning("whatsapp_enviar falhou com HTTP %s", status)
            return f"Falhou: a ponte do WhatsApp recusou o envio (HTTP {status})."
        msg_id = data.get("id")
        if isinstance(msg_id, dict):
            msg_id = msg_id.get("_serialized") or msg_id.get("id")
        _LOGGER.info("whatsapp_enviar: mensagem enviada via sessão %s", self._session)
        return (
            f"Mensagem enviada no WhatsApp (id: {msg_id})."
            if msg_id
            else "Mensagem enviada no WhatsApp."
        )


def load_whatsapp_ponte_tools(values: Mapping[str, str] | None = None) -> dict[str, Tool]:
    """Carrega `whatsapp_enviar` se `WAHA_API_KEY` (ou `WAHA_API_KEY_FILE`) existir."""
    env = values if values is not None else os.environ
    api_key = env.get("WAHA_API_KEY", "").strip()
    key_file = env.get("WAHA_API_KEY_FILE", "").strip()
    if not api_key and key_file:
        try:
            api_key = Path(key_file).read_text(encoding="utf-8").strip()
        except OSError:
            _LOGGER.warning("WhatsApp ponte desligada: arquivo de chave ilegível")
            return {}
    if not api_key:
        return {}
    url = env.get("WAHA_URL", _DEFAULT_URL).strip() or _DEFAULT_URL
    session = env.get("WAHA_SESSION", _DEFAULT_SESSION).strip() or _DEFAULT_SESSION
    try:
        return WhatsAppPonteTools(url, session, api_key).tools()
    except ValueError as error:
        _LOGGER.warning("WhatsApp ponte desligada: %s", error)
        return {}
