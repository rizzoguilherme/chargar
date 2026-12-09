"""Cliente do MCP (JSON-RPC sobre HTTP) para os servidores do operador, só biblioteca padrão.

Cada servidor recebe um `POST` com o token em um cabeçalho configurável (padrão
`Authorization: Bearer <token>`; `scheme=""` envia só o token, como em `x-api-key`). O cliente faz
`initialize` + `notifications/initialized` uma vez, guarda o `Mcp-Session-Id` e lê resposta JSON ou
SSE. O token vem de um arquivo, nunca da configuração em linha, e não aparece em `repr`, erro ou log.
"""

from __future__ import annotations

import base64
import http.client
import itertools
import json
import re
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Mapping
from urllib.parse import urlsplit

PROTOCOL_VERSION = "2025-06-18"
MAX_RESPONSE_BYTES = (
    16_777_216  # o Gmail do Zapier devolve ~1,6 MB; o código enxuga antes do modelo
)
_TOKEN_FORMAT = re.compile(r"^[\x21-\x7e]{32,512}$")
_SESSION_ID = re.compile(r"^[\x21-\x7e]{1,256}$")
_VERSION_FORMAT = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_SESSION_LOST = {400, 404}

# Devolve (status, corpo) ou (status, corpo, cabeçalhos da resposta); o terceiro é opcional.
Transport = Callable[[str, dict[str, str], bytes, float], tuple[Any, ...]]


class McpError(RuntimeError):
    """Falha sanitizada ao falar com um servidor MCP; nunca carrega o corpo da resposta."""


class McpToolError(McpError):
    """A ferramenta rodou e falhou (`isError`): o servidor está de pé e não deve ser pausado."""


class McpReadError(McpError):
    """O servidor aceitou a conexão mas não terminou de responder; o chamador não deve pausá-lo."""


@dataclass(frozen=True)
class McpServer:
    """Destino de um servidor MCP; o token fica fora de `repr`."""

    name: str
    url: str
    description: str
    token: str = field(repr=False)
    header: str = "Authorization"
    scheme: str = "Bearer"
    cloud: bool = False

    def auth_value(self) -> str:
        """Valor do cabeçalho de autenticação: `<scheme> <token>` ou só o token."""
        return f"{self.scheme} {self.token}" if self.scheme else self.token


def read_token_file(path: str) -> str:
    """Lê um token de arquivo; falha com mensagem genérica, sem caminho nem conteúdo."""
    try:
        token = Path(path).read_text(encoding="utf-8").strip()
    except (OSError, UnicodeError):
        raise McpError("Não foi possível ler o arquivo de token do servidor MCP") from None
    if not _TOKEN_FORMAT.fullmatch(token):
        raise McpError("Arquivo de token do servidor MCP com formato inválido")
    return token


def _default_transport(
    url: str, headers: dict[str, str], body: bytes, timeout: float
) -> tuple[int, bytes, dict[str, str]]:
    """Envia um `POST` e devolve status, corpo (com limite) e cabeçalhos em minúsculas."""
    parsed = urlsplit(url)
    factory = (
        http.client.HTTPSConnection if parsed.scheme == "https" else http.client.HTTPConnection
    )
    connection = factory(parsed.netloc, timeout=timeout)
    try:
        try:
            connection.request("POST", parsed.path or "/", body=body, headers=headers)
        except (http.client.HTTPException, OSError):
            raise McpError("Falha de rede ao falar com o servidor MCP") from None
        try:
            response = connection.getresponse()
            raw = response.read(MAX_RESPONSE_BYTES + 1)
        except (http.client.HTTPException, OSError):
            raise McpReadError("Servidor MCP não terminou de responder") from None
        return response.status, raw, {k.lower(): v for k, v in response.getheaders()}
    finally:
        connection.close()


class _SessionLost(Exception):
    """A sessão do servidor expirou (HTTP 400/404 com sessão aberta); interna ao cliente."""


class McpHttpClient:
    """Cliente de um servidor MCP: `initialize` uma vez e sessão reaproveitada."""

    def __init__(
        self,
        server: McpServer,
        *,
        transport: Transport | None = None,
        timeout: float = 10.0,
        call_timeout: float | None = None,
    ) -> None:
        """Guarda o destino; `transport` existe para testes sem rede.

        `timeout` vale para `initialize` e `tools/list`; `call_timeout` (padrão: o mesmo) para
        `tools/call`, que costuma demorar mais.
        """
        self._server = server
        self._transport = transport or _default_transport
        self._timeout = timeout
        self._call_timeout = timeout if call_timeout is None else call_timeout
        self._ids = itertools.count(1)
        self._lock = threading.Lock()  # protege `_ready`/`_session` entre chat e polling
        self._ready = False
        self._session: str | None = None
        self._version = PROTOCOL_VERSION

    @property
    def name(self) -> str:
        """Nome curto do servidor, usado pelo modelo em `execute_code`."""
        return self._server.name

    def list_tools(self) -> list[dict[str, Any]]:
        """Lista as ferramentas anunciadas pelo servidor."""
        result = self._rpc("tools/list", {})
        tools = result.get("tools") if isinstance(result, dict) else None
        if not isinstance(tools, list):
            raise McpError("Resposta inválida do servidor MCP")
        return [t for t in tools if isinstance(t, dict) and isinstance(t.get("name"), str)]

    def call_tool(self, name: str, arguments: Mapping[str, Any]) -> str:
        """Chama uma ferramenta e devolve só o texto do resultado."""
        return self.call_tool_parts(name, arguments)[0]

    def call_tool_parts(self, name: str, arguments: Mapping[str, Any]) -> tuple[str, list[bytes]]:
        """Chama uma ferramenta e devolve o texto e as imagens (conteúdo `image`, decodificado)."""
        text, images, _ = self.call_tool_attachments(name, arguments)
        return text, images

    def call_tool_attachments(
        self, name: str, arguments: Mapping[str, Any]
    ) -> tuple[str, list[bytes], list[tuple[str, bytes]]]:
        """Chama uma ferramenta e devolve texto, imagens (`image`) e arquivos (`file`)."""
        result = self._rpc("tools/call", {"name": name, "arguments": dict(arguments)})
        if not isinstance(result, dict):
            raise McpError("Resposta inválida do servidor MCP")
        if result.get("isError") is True:
            raise McpToolError(
                "A ação do servidor MCP falhou: confira os argumentos (params, tool_name) e tente de novo"
            )
        parts = result.get("content")
        if not isinstance(parts, list):
            raise McpError("Resposta inválida do servidor MCP")
        text = "\n".join(
            p["text"] for p in parts if isinstance(p, dict) and isinstance(p.get("text"), str)
        )
        images: list[bytes] = []
        files: list[tuple[str, bytes]] = []
        for part in parts:
            if not isinstance(part, dict):
                continue
            if part.get("type") == "image":
                try:
                    images.append(base64.b64decode(str(part.get("data", "")), validate=True))
                except ValueError:
                    raise McpError("Imagem inválida do servidor MCP") from None
            elif part.get("type") == "file":
                fname = part.get("name")
                if not isinstance(fname, str) or not fname.strip():
                    raise McpError("Arquivo sem nome do servidor MCP")
                try:
                    files.append(
                        (fname.strip(), base64.b64decode(str(part.get("data", "")), validate=True))
                    )
                except ValueError:
                    raise McpError("Arquivo inválido do servidor MCP") from None
        return text, images, files

    def _rpc(self, method: str, params: Mapping[str, Any]) -> Any:
        """Garante a sessão e envia a requisição; refaz o `initialize` uma vez se a sessão cair."""
        for attempt in (1, 2):
            self._ensure_session()
            session = self._session
            try:
                return self._request(method, params)
            except _SessionLost:
                with self._lock:
                    if self._session == session:  # outra thread pode já ter refeito a sessão
                        self._ready, self._session = False, None
                if attempt == 2:
                    raise McpError("Servidor MCP recusou a sessão") from None
        raise AssertionError("inalcançável")  # pragma: no cover

    def _ensure_session(self) -> None:
        """Faz `initialize` e `notifications/initialized` uma única vez por sessão, mesmo com threads."""
        with self._lock:
            if self._ready:
                return
            params = {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {},
                "clientInfo": {"name": "central-ia", "version": "1"},
            }
            result = self._request("initialize", params, session_check=False)
            version = result.get("protocolVersion") if isinstance(result, dict) else None
            if isinstance(version, str) and _VERSION_FORMAT.fullmatch(version):
                self._version = version
            notice = {"jsonrpc": "2.0", "method": "notifications/initialized"}
            self._post(notice, self._timeout, ok_status={200, 202, 204}, session_check=False)
            self._ready = True

    def _request(
        self, method: str, params: Mapping[str, Any], *, session_check: bool = True
    ) -> Any:
        """Envia uma requisição JSON-RPC e devolve o campo `result`."""
        request_id = next(self._ids)
        payload = {"jsonrpc": "2.0", "id": request_id, "method": method, "params": params}
        timeout = self._call_timeout if method == "tools/call" else self._timeout
        raw = self._post(payload, timeout, ok_status={200}, session_check=session_check)
        message = _parse_message(raw, request_id)
        if "error" in message:
            raise McpError("O servidor MCP reportou erro")
        return message.get("result")

    def _post(
        self, payload: dict[str, Any], timeout: float, *, ok_status: set[int], session_check: bool
    ) -> bytes:
        """Faz o `POST` com os cabeçalhos fixos, guarda a sessão e valida status e tamanho."""
        headers = {
            self._server.header: self._server.auth_value(),
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
            "MCP-Protocol-Version": self._version,
        }
        if self._session:
            headers["Mcp-Session-Id"] = self._session
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        reply = self._transport(self._server.url, headers, body, timeout)
        status, raw = reply[0], reply[1]
        if len(reply) > 2:
            session = {k.lower(): v for k, v in reply[2].items()}.get("mcp-session-id")
            if isinstance(session, str) and _SESSION_ID.fullmatch(session):
                self._session = session
        if status not in ok_status:
            if session_check and self._session and status in _SESSION_LOST:
                raise _SessionLost
            raise McpError(f"Servidor MCP recusou a chamada (HTTP {status})")
        if len(raw) > MAX_RESPONSE_BYTES:
            raise McpError("Resposta do servidor MCP acima do limite")
        return raw


def _parse_message(raw: bytes, request_id: int) -> dict[str, Any]:
    """Lê a resposta em JSON puro ou SSE e devolve a mensagem JSON-RPC cujo `id` bate."""
    try:
        text = raw.decode("utf-8")
    except UnicodeError:
        raise McpError("Resposta inválida do servidor MCP") from None
    if text.lstrip().startswith("{"):
        candidates = [text]
    else:  # SSE: eventos separados por linha em branco; as linhas `data:` formam o JSON
        candidates = [
            "\n".join(
                line[5:].lstrip(" ") for line in event.splitlines() if line.startswith("data:")
            )
            for event in re.split(r"\r?\n\r?\n", text)
        ]
    for candidate in candidates:
        try:
            message = json.loads(candidate)
        except json.JSONDecodeError:
            continue
        if isinstance(message, dict) and message.get("id") == request_id:
            return message
    raise McpError("Resposta inválida do servidor MCP")
