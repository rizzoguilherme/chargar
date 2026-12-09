"""Base dos módulos Google do dono: escopos, transporte HTTPS e token; nunca imprime segredos."""

from __future__ import annotations

import http.client
import json
import re
import time
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlencode

_A = "https://www.googleapis.com/auth/"
SCOPE_GMAIL_READ = _A + "gmail.readonly"
SCOPE_GMAIL_SEND = _A + "gmail.send"
SCOPE_DRIVE = _A + "drive"
SCOPE_SHEETS = _A + "spreadsheets"
SCOPE_TASKS = _A + "tasks"
ALL_SCOPES = (
    _A + "calendar.events.owned",
    SCOPE_GMAIL_READ,
    SCOPE_GMAIL_SEND,
    SCOPE_DRIVE,
    SCOPE_SHEETS,
    SCOPE_TASKS,
)
_HOSTS = {
    "oauth2.googleapis.com",
    "www.googleapis.com",
    "sheets.googleapis.com",
}
_MAX_RESPONSE = 2_000_000
_ID = re.compile(r"[A-Za-z0-9_-]{1,128}")
Request = Callable[[str, str, str, bytes, dict[str, str]], tuple[int, bytes]]


def google_http(
    method: str, host: str, path: str, body: bytes, headers: dict[str, str]
) -> tuple[int, bytes]:
    """HTTPS sem redirect ou retry; somente hosts Google definidos pelo código."""
    if host not in _HOSTS:
        raise ValueError("destino Google inválido")
    connection = http.client.HTTPSConnection(host, timeout=20)
    try:
        connection.request(method, path, body or None, headers)
        response = connection.getresponse()
        raw = response.read(_MAX_RESPONSE + 1)
        if len(raw) > _MAX_RESPONSE:
            raise ValueError("resposta Google excede o limite")
        return response.status, raw
    finally:
        connection.close()


def google_id(arguments: dict[str, Any], name: str) -> str:
    """Identificador Google seguro para entrar em caminho de URL."""
    value = arguments.get(name)
    if not isinstance(value, str) or not _ID.fullmatch(value):
        raise ValueError(f"{name} inválido")
    return value


class GoogleClient:
    """Renova o token e chama a API; erros nunca carregam conteúdo privado da resposta."""

    def __init__(self, credentials: dict[str, str], request: Request = google_http) -> None:
        """Guarda credenciais fora de repr e injeta transporte para testes."""
        self._credentials = dict(credentials)
        self._request = request
        self._token = ""
        self._expires = 0.0

    def __repr__(self) -> str:
        """Nunca mostra credenciais."""
        return "GoogleClient()"

    def _access_token(self) -> str:
        if self._token and time.monotonic() < self._expires:
            return self._token
        form = urlencode(
            {
                "client_id": self._credentials["client_id"],
                "client_secret": self._credentials["client_secret"],
                "refresh_token": self._credentials["refresh_token"],
                "grant_type": "refresh_token",
            }
        ).encode()
        try:
            status, raw = self._request(
                "POST",
                "oauth2.googleapis.com",
                "/token",
                form,
                {"Content-Type": "application/x-www-form-urlencoded"},
            )
            reply = json.loads(raw) if status == 200 else {}
            token, ttl = reply.get("access_token"), reply.get("expires_in", 0)
        except (OSError, http.client.HTTPException, ValueError, AttributeError):
            raise ValueError("falha ao autorizar o Google; nada foi enviado") from None
        if not isinstance(token, str) or not token or "\r" in token or "\n" in token:
            raise ValueError("é necessário autorizar novamente o Google")
        if isinstance(ttl, int) and ttl > 120:
            self._token, self._expires = token, time.monotonic() + ttl - 60
        return token

    def call(
        self,
        method: str,
        host: str,
        path: str,
        body: bytes | dict[str, Any] | None = None,
        *,
        write: bool = False,
        content_type: str = "application/json",
        text: bool = False,
    ) -> dict[str, Any]:
        """Uma chamada sem retry; escrita com resultado incerto manda conferir antes de repetir."""
        access = self._access_token()
        data = json.dumps(body, ensure_ascii=False).encode() if isinstance(body, dict) else body
        headers = {"Authorization": f"Bearer {access}"}
        if data:
            headers["Content-Type"] = content_type
        uncertain = (
            "não foi possível confirmar a gravação no Google; confira antes de repetir"
            if write
            else "falha ao consultar o Google"
        )
        try:
            status, raw = self._request(method, host, path, data or b"", headers)
        except (OSError, http.client.HTTPException, ValueError):
            raise ValueError(uncertain) from None
        if status >= 500:
            raise ValueError(uncertain)
        if not 200 <= status < 300:
            raise ValueError(f"Google recusou o pedido (HTTP {status}); nada foi declarado feito")
        if text:  # exportação/download: texto puro, não JSON
            return {"texto": raw.decode("utf-8", "replace")}
        if not raw:
            return {}
        try:
            result = json.loads(raw)
        except ValueError:
            raise ValueError(uncertain) from None
        if not isinstance(result, dict):
            raise ValueError(uncertain)
        return result


def load_credentials(token_file: str, scope: str) -> dict[str, str] | None:
    """Lê o token do dono; `None` se ele não concedeu `scope` (módulo fica desligado)."""
    try:
        raw = Path(token_file).read_bytes()
        if len(raw) > 16384:
            raise ValueError("arquivo excede limite")
        data = json.loads(raw)
        if not isinstance(data, dict):
            raise ValueError("formato inválido")
    except (OSError, ValueError):
        raise ValueError("não foi possível ler credenciais do Google") from None
    for key in ("client_id", "client_secret", "refresh_token"):
        if not isinstance(data.get(key), str) or not data[key].strip() or len(data[key]) > 4096:
            raise ValueError("credenciais do Google incompletas")
    scopes = data.get("scope")
    if not isinstance(scopes, str) or scope not in scopes.split():
        return None
    return {key: data[key] for key in ("client_id", "client_secret", "refresh_token")}


def only_keys(arguments: Any, allowed: set[str]) -> dict[str, Any]:
    """Recusa argumentos que não sejam objeto ou tragam chave fora da lista."""
    if not isinstance(arguments, dict) or set(arguments) - allowed:
        raise ValueError("argumentos inválidos")
    return arguments


def text_arg(arguments: dict[str, Any], name: str, limit: int, required: bool = False) -> str:
    """Texto sem caractere de controle (exceto quebra de linha e tab) e com tamanho limitado."""
    value = arguments.get(name, "")
    if not isinstance(value, str) or len(value) > limit or (required and not value.strip()):
        raise ValueError(f"{name} deve ser texto de até {limit} caracteres")
    if any(ord(c) < 32 and c not in "\n\t" for c in value):
        raise ValueError(f"{name} contém caractere de controle")
    return value.strip()
