"""Cliente mínimo e parsing seguro para a WhatsApp Cloud API."""

from __future__ import annotations

import hmac
import http.client
import json
import mimetypes
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Mapping
from urllib.parse import urlsplit
from uuid import uuid4


_PHONE = re.compile(r"^\+[1-9][0-9]{7,14}$")
_MAX_TEXT_BYTES = 4096
_MAX_DOCUMENT_BYTES = 16 * 1024 * 1024


class WhatsAppError(RuntimeError):
    """Erro operacional sanitizado da integração com a Meta."""

    def __init__(self, message: str, *, api_code: int | None = None) -> None:
        """Preserva só o código numérico da Meta, nunca sua mensagem externa."""
        super().__init__(message)
        self.api_code = api_code if type(api_code) is int and 0 <= api_code <= 2**31 - 1 else None


@dataclass(frozen=True)
class _HttpRequest:
    """Requisição mínima usada pelo cliente e pelos dublês de teste."""

    url: str
    data: bytes
    headers: Mapping[str, str]
    method: str

    def get_header(self, name: str) -> str | None:
        """Retorna um cabeçalho sem expor o conteúdo da requisição."""
        wanted = name.lower()
        return next((value for key, value in self.headers.items() if key.lower() == wanted), None)


@dataclass(frozen=True)
class WhatsAppConfig:
    """Configuração necessária para chamadas autenticadas à Cloud API."""

    access_token: str
    phone_number_id: str
    api_version: str = "v26.0"

    @classmethod
    def from_environment(cls, environ: Mapping[str, str] | None = None) -> "WhatsAppConfig":
        """Carrega a configuração sem registrar ou retornar o token em mensagens de erro."""
        values = environ if environ is not None else os.environ
        access_token = values.get("WHATSAPP_ACCESS_TOKEN", "").strip()
        phone_number_id = values.get("WHATSAPP_PHONE_NUMBER_ID", "").strip()
        api_version = values.get("WHATSAPP_API_VERSION", "v26.0").strip() or "v26.0"
        if not access_token or not phone_number_id:
            raise WhatsAppError("WHATSAPP_ACCESS_TOKEN e WHATSAPP_PHONE_NUMBER_ID são obrigatórios")
        if not re.fullmatch(r"v[0-9]+\.[0-9]+", api_version):
            raise WhatsAppError("WHATSAPP_API_VERSION inválida")
        return cls(access_token, phone_number_id, api_version)


class WhatsAppClient:
    """Cliente síncrono para texto, upload de PDF e envio de documento."""

    def __init__(
        self,
        config: WhatsAppConfig,
        *,
        opener: Callable[..., Any] | None = None,
        timeout: float = 30.0,
    ) -> None:
        """Cria o cliente; `opener` existe para testes sem rede."""
        self._config = config
        self._opener = opener
        self._timeout = timeout

    def send_text(self, recipient: str, body: str) -> str:
        """Envia texto e retorna o identificador da mensagem criada."""
        _validate_phone(recipient)
        if not isinstance(body, str) or not body.strip():
            raise WhatsAppError("Texto vazio")
        if len(body.encode("utf-8")) > _MAX_TEXT_BYTES:
            raise WhatsAppError("Texto acima do limite")
        payload = {
            "messaging_product": "whatsapp",
            "recipient_type": "individual",
            "to": recipient,
            "type": "text",
            "text": {"preview_url": False, "body": body},
        }
        return self._post_json("messages", payload)

    def upload_document(self, path: Path) -> str:
        """Faz upload de um PDF local e retorna o identificador de mídia."""
        if not isinstance(path, Path) or not path.is_file():
            raise WhatsAppError("PDF inexistente")
        size = path.stat().st_size
        if size <= 0 or size > _MAX_DOCUMENT_BYTES:
            raise WhatsAppError("PDF acima do limite permitido")
        content_type = mimetypes.guess_type(path.name)[0] or "application/pdf"
        boundary = "----central-ia-" + uuid4().hex
        data = _multipart_body(boundary, path.name, content_type, path.read_bytes())
        request = _HttpRequest(
            self._url("media"),
            data=data,
            headers={
                "Authorization": f"Bearer {self._config.access_token}",
                "Content-Type": f"multipart/form-data; boundary={boundary}",
            },
            method="POST",
        )
        response = self._open(request)
        result = self._read_json(response)
        media_id = result.get("id") if isinstance(result, dict) else None
        if not isinstance(media_id, str) or not media_id:
            raise WhatsAppError("Resposta de upload inválida")
        return media_id

    def send_document(
        self,
        recipient: str,
        media_id: str,
        filename: str = "gru.pdf",
        caption: str | None = None,
    ) -> str:
        """Envia um documento já hospedado na mídia da Meta."""
        _validate_phone(recipient)
        if not isinstance(media_id, str) or not media_id.strip():
            raise WhatsAppError("Identificador de mídia inválido")
        if not isinstance(filename, str) or not re.fullmatch(r"[A-Za-z0-9_.-]{1,128}", filename):
            raise WhatsAppError("Nome de arquivo inválido")
        document: dict[str, str] = {"id": media_id, "filename": filename}
        if caption is not None:
            if not isinstance(caption, str) or len(caption.encode("utf-8")) > _MAX_TEXT_BYTES:
                raise WhatsAppError("Legenda acima do limite")
            document["caption"] = caption
        payload = {
            "messaging_product": "whatsapp",
            "recipient_type": "individual",
            "to": recipient,
            "type": "document",
            "document": document,
        }
        return self._post_json("messages", payload)

    def _url(self, resource: str) -> str:
        return (
            f"https://graph.facebook.com/{self._config.api_version}/"
            f"{self._config.phone_number_id}/{resource}"
        )

    def _open(self, request: _HttpRequest) -> Any:
        try:
            if self._opener is not None:
                return self._opener(request, timeout=self._timeout)
            parsed = urlsplit(request.url)
            if parsed.scheme != "https" or not parsed.netloc:
                raise WhatsAppError("URL da API do WhatsApp inválida")
            connection = http.client.HTTPSConnection(parsed.netloc, timeout=self._timeout)
            path = parsed.path or "/"
            if parsed.query:
                path += "?" + parsed.query
            connection.request(
                request.method, path, body=request.data, headers=dict(request.headers)
            )
            return connection.getresponse()
        except (http.client.HTTPException, OSError) as error:
            raise WhatsAppError("Falha na chamada à API do WhatsApp") from error

    def _post_json(self, resource: str, payload: Mapping[str, Any]) -> str:
        request = _HttpRequest(
            self._url(resource),
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {self._config.access_token}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        response = self._open(request)
        result = self._read_json(response)
        messages = result.get("messages") if isinstance(result, dict) else None
        first = messages[0] if isinstance(messages, list) and messages else None
        message_id = first.get("id") if isinstance(first, dict) else None
        if not isinstance(message_id, str) or not message_id:
            raise WhatsAppError("Resposta da API sem identificador de mensagem")
        return message_id

    @staticmethod
    def _read_json(response: Any) -> dict[str, Any]:
        try:
            raw = response.read(1_048_577)
            if hasattr(response, "close"):
                response.close()
            if len(raw) > 1_048_576:
                raise WhatsAppError("Resposta da API acima do limite")
            result = json.loads(raw.decode("utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError) as error:
            raise WhatsAppError("Resposta inválida da API do WhatsApp") from error
        if not isinstance(result, dict):
            raise WhatsAppError("Resposta inválida da API do WhatsApp")
        if "error" in result:
            error = result["error"]
            code = error.get("code") if isinstance(error, dict) else None
            raise WhatsAppError("A API do WhatsApp recusou a operação", api_code=code)
        return result


def verify_webhook_challenge(mode: str, token: str, challenge: str, expected_token: str) -> str:
    """Valida o desafio GET usado pela verificação de webhook da Meta."""
    if (
        mode != "subscribe"
        or not isinstance(token, str)
        or not isinstance(expected_token, str)
        or not hmac.compare_digest(token, expected_token)
        or not isinstance(challenge, str)
        or len(challenge.encode("utf-8")) > 256
    ):
        raise ValueError("Desafio de webhook inválido")
    return challenge


def extract_incoming_messages(payload: Mapping[str, Any]) -> list[tuple[str, str, str]]:
    """Extrai `(remetente, id, texto)` de eventos de texto, ignorando status e mídia."""
    if not isinstance(payload, Mapping) or payload.get("object") != "whatsapp_business_account":
        return []
    messages: list[tuple[str, str, str]] = []
    entries = payload.get("entry")
    if not isinstance(entries, list) or len(entries) > 100:
        return messages
    for entry in entries:
        if not isinstance(entry, Mapping):
            continue
        changes = entry.get("changes")
        if not isinstance(changes, list) or len(changes) > 100:
            continue
        for change in changes:
            if not isinstance(change, Mapping):
                continue
            value = change.get("value")
            if not isinstance(value, Mapping):
                continue
            raw_messages = value.get("messages")
            if not isinstance(raw_messages, list) or len(raw_messages) > 100:
                continue
            for message in raw_messages:
                if not isinstance(message, Mapping) or message.get("type") != "text":
                    continue
                sender, message_id = message.get("from"), message.get("id")
                if isinstance(sender, str) and sender.isdigit():
                    sender = "+" + sender
                text = message.get("text")
                body = text.get("body") if isinstance(text, Mapping) else None
                if (
                    isinstance(sender, str)
                    and _PHONE.fullmatch(sender)
                    and isinstance(message_id, str)
                    and 1 <= len(message_id) <= 256
                    and isinstance(body, str)
                    and body.strip()
                    and len(body.encode("utf-8")) <= _MAX_TEXT_BYTES
                ):
                    messages.append((sender, message_id, body))
    return messages


def _validate_phone(phone: str) -> None:
    if not isinstance(phone, str) or not _PHONE.fullmatch(phone):
        raise WhatsAppError("Número de WhatsApp inválido")


def _multipart_body(boundary: str, filename: str, content_type: str, content: bytes) -> bytes:
    prefix = (
        f"--{boundary}\r\n"
        'Content-Disposition: form-data; name="messaging_product"\r\n\r\n'
        "whatsapp\r\n"
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="file"; filename="{filename}"\r\n'
        f"Content-Type: {content_type}\r\n\r\n"
    ).encode("utf-8")
    return prefix + content + f"\r\n--{boundary}--\r\n".encode("ascii")
