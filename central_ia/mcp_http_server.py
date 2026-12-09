"""Servidor MCP mínimo para o PC de casa: JSON-RPC sobre HTTP, só biblioteca padrão.

Escuta só no endereço de `MCP_HOST` (padrão 127.0.0.1; no PC, o IP Tailscale), aceita `POST /mcp`
com `Authorization: Bearer <token>` e expõe as ferramentas registradas. Cada ferramenta recebe
os argumentos já como dicionário e devolve texto curto. Ver `docs/mcp-code-mode.md`.

Variáveis: `MCP_TOKEN_FILE` (obrigatória, mínimo de 32 caracteres), `MCP_HOST` e `MCP_PORT`
(padrão 8700). Módulos opcionais: `NOTION_TOKEN_FILE`, `OBSIDIAN_VAULT`,
`CALENDAR_ICS_FILE`, `PLANILHAS_DIR` (pasta de .xlsx), `DOCUMENTOS_DIR` (pasta de PDF/docx/pptx/txt/md), `WEB_LER=1` (navegação só leitura, precisa de Playwright),
`OPENALEX_KEY_FILE` (busca acadêmica `openalex_buscar`/`openalex_obra`; fonte pública, roda na e5) e, na e5, `E2_OPS_HOST` (`usuario@host`) com `E2_OPS_KEY` (chave SSH).
`MCP_DEMO=0` desliga a ferramenta de exemplo `agora`.
`MCP_WRITE_TOKEN_FILE` (token do Chargar, diferente do de leitura): só quem apresenta esse token vê e
chama as escritas do Google (`GOOGLE_WRITE_TOOLS`); o token comum só lê. Sem a variável, ninguém escreve.
"""

from __future__ import annotations

import base64
import hmac
import json
import logging
import os
import sys
from dataclasses import dataclass
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Callable, Mapping

from central_ia.mcp_client import PROTOCOL_VERSION, McpError, read_token_file

_LOGGER = logging.getLogger(__name__)
_MAX_BODY_BYTES = 65_536
_DEFAULT_PORT = 8700
# Escritas do Google: anunciadas e executáveis só com o token de escrita (o do Chargar, que as passa
# pelo cartão do `write_gate`). Um teste confere que a lista cobre toda escrita Google registrada.
GOOGLE_WRITE_TOOLS = frozenset(
    {
        "agenda_criar_evento",
        "gmail_enviar",
        "drive_criar",
        "drive_atualizar",
        "drive_apagar",
        "drive_compartilhar",
        "planilha_google_atualizar",
        "tarefas_criar",
        "tarefas_concluir",
    }
)


@dataclass(frozen=True)
class ToolImage:
    """Resultado com imagem (ex.: print da tela): vai como conteúdo `image` do MCP, além do texto."""

    text: str
    data: bytes
    mime_type: str = "image/jpeg"


@dataclass(frozen=True)
class ToolFile:
    """Resultado com arquivo (ex.: planilha/PDF do PC): vai como conteúdo `file` do MCP, além do texto."""

    text: str
    name: str
    data: bytes
    mime_type: str = "application/octet-stream"


@dataclass(frozen=True)
class Tool:
    """Uma ferramenta exposta; o `handler` recebe os argumentos e devolve texto, `ToolImage` ou `ToolFile`."""

    name: str
    description: str
    input_schema: dict[str, Any]
    handler: Callable[[dict[str, Any]], str | ToolImage | ToolFile]


def _now(arguments: dict[str, Any]) -> str:
    """Ferramenta de exemplo: hora local do PC, para testar a cadeia ponta a ponta."""
    del arguments
    return datetime.now().astimezone().isoformat(timespec="minutes")


DEMO_TOOLS: dict[str, Tool] = {
    "agora": Tool(
        name="agora",
        description="Hora local do PC, com fuso.",
        input_schema={"type": "object", "properties": {}},
        handler=_now,
    ),
}


def create_server(
    host: str,
    port: int,
    token: str,
    tools: Mapping[str, Tool],
    write_token: str | None = None,
) -> ThreadingHTTPServer:
    """Cria o servidor sem iniciar; `port=0` escolhe uma porta livre (usado nos testes).

    `token` só lê; `write_token` (se houver) também vê e chama `GOOGLE_WRITE_TOOLS`.
    """
    return ThreadingHTTPServer((host, port), _handler_for(token, tools, write_token))


def dispatch(message: object, tools: Mapping[str, Tool]) -> dict[str, Any] | None:
    """Responde a uma mensagem JSON-RPC; notificações (sem `id`) não têm resposta."""
    if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
        return _error(None, -32600, "requisição inválida")
    if "id" not in message:
        return None
    request_id, method = message["id"], message.get("method")
    if method == "initialize":
        return _result(
            request_id,
            {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "central-ia-casa", "version": "0.1.0"},
            },
        )
    if method == "tools/list":
        listed = [
            {"name": t.name, "description": t.description, "inputSchema": t.input_schema}
            for t in tools.values()
        ]
        return _result(request_id, {"tools": listed})
    if method == "tools/call":
        return _call(request_id, message.get("params"), tools)
    return _error(request_id, -32601, "método desconhecido")


def _call(request_id: Any, params: object, tools: Mapping[str, Tool]) -> dict[str, Any]:
    if not isinstance(params, dict):
        return _error(request_id, -32602, "parâmetros inválidos")
    name, arguments = params.get("name"), params.get("arguments", {})
    tool = tools.get(name) if isinstance(name, str) else None
    if tool is None or not isinstance(arguments, dict):
        return _error(request_id, -32602, "ferramenta ou argumentos inválidos")
    try:
        text = tool.handler(arguments)
    except (KeyError, TypeError, ValueError) as error:
        # Sem detalhes para o cliente. No log do PC vai o tipo e, só para ValueError (mensagens
        # fixas das ferramentas, sem dado do usuário), o motivo.
        reason = f": {error}" if isinstance(error, ValueError) else ""
        _LOGGER.warning("ferramenta %s falhou (%s%s)", tool.name, type(error).__name__, reason)
        return _result(request_id, {"content": [], "isError": True})
    if isinstance(text, ToolImage):
        image = {
            "type": "image",
            "data": base64.b64encode(text.data).decode("ascii"),
            "mimeType": text.mime_type,
        }
        content = [{"type": "text", "text": text.text}, image]
        return _result(request_id, {"content": content, "isError": False})
    if isinstance(text, ToolFile):
        file_part = {
            "type": "file",
            "name": text.name,
            "data": base64.b64encode(text.data).decode("ascii"),
            "mimeType": text.mime_type,
        }
        content = [{"type": "text", "text": text.text}, file_part]
        return _result(request_id, {"content": content, "isError": False})
    return _result(request_id, {"content": [{"type": "text", "text": text}], "isError": False})


def _result(request_id: Any, result: dict[str, Any]) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": request_id, "result": result}


def _error(request_id: Any, code: int, message: str) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": request_id, "error": {"code": code, "message": message}}


def _authorized(header: str | None, token: str) -> bool:
    prefix = "Bearer "
    if header is None or not header.startswith(prefix):
        return False
    return hmac.compare_digest(header[len(prefix) :].encode("utf-8"), token.encode("utf-8"))


def _handler_for(
    token: str, tools: Mapping[str, Tool], write_token: str | None = None
) -> type[BaseHTTPRequestHandler]:
    """Cria o manipulador com os tokens e as ferramentas já presos ao servidor."""
    readable = {name: tool for name, tool in tools.items() if name not in GOOGLE_WRITE_TOOLS}

    class _Handler(BaseHTTPRequestHandler):
        """Um `POST /mcp` por requisição; sem sessão, sem `GET`."""

        server_version = "central-ia-mcp"

        def do_POST(self) -> None:  # noqa: N802
            """Valida caminho, token e tamanho, depois despacha a mensagem."""
            if self.path != "/mcp":
                self._send(404, None)
                return
            header = self.headers.get("Authorization")
            can_write = write_token is not None and _authorized(header, write_token)
            if not (_authorized(header, token) or can_write):
                self._send(401, None)
                return
            length = self._content_length()
            if length is None or length > _MAX_BODY_BYTES:
                self._send(413, None)
                return
            try:
                message = json.loads(self.rfile.read(length).decode("utf-8"))
            except (UnicodeError, json.JSONDecodeError):
                self._send(400, None)
                return
            reply = dispatch(message, tools if can_write else readable)
            self._send(202 if reply is None else 200, reply)

        def _content_length(self) -> int | None:
            try:
                length = int(self.headers.get("Content-Length", ""))
            except ValueError:
                return None
            return length if 0 < length else None

        def _send(self, status: int, payload: dict[str, Any] | None) -> None:
            raw = b"" if payload is None else json.dumps(payload, ensure_ascii=False).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def log_message(self, format: str, *args: object) -> None:
            """Registro de acesso só em depuração: sem cabeçalhos nem corpo."""
            _LOGGER.debug("mcp %s", format % args)

    return _Handler


def _optional_modules(values: Mapping[str, str]) -> dict[str, Tool]:
    """Ferramentas dos módulos ligados por variável de ambiente.

    Várias só leem; as de escrita (Notion, Obsidian, Google) são reconhecidas pelo nome e o Chargar
    só as executa pelo cartão do `write_gate`.
    """
    from central_ia.calendar_google_tools import load_google_calendar_tools
    from central_ia.calendar_tools import load_calendar_tools
    from central_ia.documentos_tools import load_documentos_tools
    from central_ia.drive_google_tools import load_drive_tools
    from central_ia.gmail_google_tools import load_gmail_tools
    from central_ia.memoria_tools import load_memoria_tools
    from central_ia.notion_tools import load_notion_tools
    from central_ia.obsidian_tools import load_obsidian_tools
    from central_ia.openalex_tools import load_openalex_tools
    from central_ia.planilha_tools import load_planilha_tools
    from central_ia.sheets_google_tools import load_sheets_tools
    from central_ia.tasks_google_tools import load_tasks_tools
    from central_ia.tesouraria_tools import load_tesouraria_tools
    from central_ia.tuya_tools import load_tuya_tools
    from central_ia.web_tools import load_web_tools

    loaders = (
        ("WEB_LER", load_web_tools),
        ("OPENALEX_KEY_FILE", load_openalex_tools),
        ("NOTION_TOKEN_FILE", load_notion_tools),
        ("TUYA_CREDENTIALS_FILE", load_tuya_tools),
        ("OBSIDIAN_VAULT", load_obsidian_tools),
        ("MEMORIA_DB", load_memoria_tools),
        ("TESOURARIA_DB", load_tesouraria_tools),
        ("PLANILHAS_DIR", load_planilha_tools),
        ("DOCUMENTOS_DIR", load_documentos_tools),
        ("CALENDAR_ICS_FILE", load_calendar_tools),
        ("GOOGLE_CALENDAR_TOKEN_FILE", load_google_calendar_tools),
        ("GOOGLE_CALENDAR_TOKEN_FILE", load_gmail_tools),
        ("GOOGLE_CALENDAR_TOKEN_FILE", load_drive_tools),
        ("GOOGLE_CALENDAR_TOKEN_FILE", load_sheets_tools),
        ("GOOGLE_CALENDAR_TOKEN_FILE", load_tasks_tools),
    )
    tools: dict[str, Tool] = {}
    if sys.platform == "win32":
        from central_ia.pc_tools import PcTools

        tools.update(PcTools().tools())
        from central_ia.agente_sessoes import load_agente_tools
        from central_ia.arquivos_tools import load_arquivos_tools

        from central_ia.openbot_tools import load_openbot_tools
        from central_ia.whatsapp_ponte_tools import load_whatsapp_ponte_tools

        tools.update(load_arquivos_tools())
        tools.update(load_agente_tools())
        tools.update(load_openbot_tools(values))
        tools.update(load_whatsapp_ponte_tools(values))
    for variable, load in loaders:
        if values.get(variable, "").strip():
            tools.update(load(values[variable].strip()))
    if values.get("E2_OPS_HOST", "").strip():
        from central_ia.e2_tools import load_e2_tools

        tools.update(load_e2_tools(values["E2_OPS_HOST"].strip(), values.get("E2_OPS_KEY", "")))
    return tools


def _base_tools(values: Mapping[str, str]) -> dict[str, Tool]:
    """Ferramenta de exemplo `agora`, salvo `MCP_DEMO=0` (na e5 ela daria a hora da e5, não a do PC)."""
    return dict(DEMO_TOOLS) if values.get("MCP_DEMO", "1").strip() != "0" else {}


def main(environ: Mapping[str, str] | None = None) -> None:
    """Sobe o servidor com a configuração do ambiente e fica ouvindo até Ctrl+C."""
    values = environ if environ is not None else os.environ
    token_file = values.get("MCP_TOKEN_FILE", "").strip()
    if not token_file:
        raise SystemExit("MCP_TOKEN_FILE é obrigatório")
    try:
        token = read_token_file(token_file)
    except McpError as error:
        raise SystemExit(str(error)) from None
    write_file = values.get("MCP_WRITE_TOKEN_FILE", "").strip()
    try:
        write_token = read_token_file(write_file) if write_file else None
    except McpError as error:
        raise SystemExit(str(error)) from None
    if write_token is not None and hmac.compare_digest(write_token.encode(), token.encode()):
        raise SystemExit("MCP_WRITE_TOKEN_FILE deve ter token diferente do de leitura")
    host = values.get("MCP_HOST", "127.0.0.1").strip() or "127.0.0.1"
    port = int(values.get("MCP_PORT", str(_DEFAULT_PORT)))
    tools = _base_tools(values)
    try:
        tools.update(_optional_modules(values))
    except (McpError, ValueError) as error:
        raise SystemExit(str(error)) from None
    server = create_server(host, port, token, tools, write_token)
    _LOGGER.info("servidor MCP ouvindo em %s:%s", *server.server_address[:2])
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        _LOGGER.info("servidor MCP encerrado")
    finally:
        server.server_close()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    # `python -m` carrega este arquivo como `__main__`; as ferramentas importam o módulo de verdade.
    # Usar o importado evita duas classes `ToolImage` (o `isinstance` falharia no print).
    from central_ia import mcp_http_server

    mcp_http_server.main()
