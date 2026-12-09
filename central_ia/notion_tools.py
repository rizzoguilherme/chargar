"""Ferramentas MCP do Notion para o servidor do PC (`mcp_http_server`).

Usa a API do Notion com um token de integração interna lido de arquivo (`NOTION_TOKEN_FILE`).
A integração só enxerga as páginas que o operador compartilhou com ela.
Erros viram `ValueError` sem corpo de resposta: o servidor registra só o nome da ferramenta.
"""

from __future__ import annotations

import http.client
import json
import os
import re
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Callable
from zoneinfo import ZoneInfo

from central_ia.mcp_client import read_token_file
from central_ia.mcp_http_server import Tool
from central_ia.bridge_types import MAX_FILE_BYTES
from central_ia.image_paths import IMAGE_MIME_TYPES, resolve_image
from central_ia.search_dates import DATE_PROPERTIES, search_interval

_HOST = "api.notion.com"
_VERSION = "2022-06-28"
_PAGE_ID = re.compile(r"^[0-9a-fA-F]{32}$|^[0-9a-fA-F]{8}(-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}$")
_MAX_RESULTS = 10
_MAX_SEARCH_PAGES = 5
_MAX_TEXT_CHARS = 4000
_MAX_NEW_PAGE_CHARS = 20_000
_MAX_RICH_TEXT_CHARS = 2000  # limite do Notion por trecho
_MAX_RESPONSE_BYTES = 1_000_000

Transport = Callable[[str, str, bytes | None], tuple[int, bytes]]


def _title(item: dict[str, Any]) -> str:
    """Título de uma página (propriedade do tipo title) ou de um banco de dados."""
    parts = item.get("title")
    if not isinstance(parts, list):
        properties = item.get("properties")
        parts = []
        if isinstance(properties, dict):
            for value in properties.values():
                if isinstance(value, dict) and value.get("type") == "title":
                    parts = value.get("title") or []
                    break
    return "".join(p.get("plain_text", "") for p in parts if isinstance(p, dict)) or "(sem título)"


def _timestamp(value: object) -> datetime | None:
    """Timestamp confiável do Notion convertido para São Paulo; sem fuso é indisponível."""
    if not isinstance(value, str):
        return None
    try:
        stamp = datetime.fromisoformat(value)
        return stamp.astimezone(ZoneInfo("America/Sao_Paulo")) if stamp.tzinfo else None
    except (ValueError, OverflowError):
        return None


def _metadata(item: dict[str, Any]) -> str:
    """Datas do objeto da API, distintas de datas escritas no conteúdo da página."""
    fields = (("Criação", "created_time"), ("Última alteração", "last_edited_time"))
    return " | ".join(
        f"{label}: {stamp.isoformat() if (stamp := _timestamp(item.get(field))) else 'indisponível'}"
        for label, field in fields
    )


def _block_text(block: dict[str, Any]) -> str:
    """Texto simples de um bloco; blocos sem texto (imagem, divisor) viram vazio."""
    kind = str(block.get("type"))
    content = block.get(kind)
    if (
        kind in ("child_page", "child_database")
        and isinstance(content, dict)
        and content.get("title")
    ):
        label = "subpágina" if kind == "child_page" else "banco de dados"
        return f"[{label}] {content['title']} | {block.get('id', '')}"
    parts = content.get("rich_text") if isinstance(content, dict) else None
    if not isinstance(parts, list):
        return ""
    return "".join(p.get("plain_text", "") for p in parts if isinstance(p, dict))


def _paragraphs(text: str) -> list[dict[str, Any]]:
    """Cada linha não vazia vira um parágrafo, cortada nos trechos que o Notion aceita."""
    step = _MAX_RICH_TEXT_CHARS
    return [
        {
            "object": "block",
            "type": "paragraph",
            "paragraph": {"rich_text": [{"type": "text", "text": {"content": line[i : i + step]}}]},
        }
        for line in text.splitlines()
        if line.strip()
        for i in range(0, len(line), step)
    ]


class NotionTools:
    """Leitura e escrita restrita no Notion; `transport` permite testes sem rede."""

    def __init__(self, token: str, transport: Transport | None = None) -> None:
        """Guarda o token (fora de `repr`) e o transporte HTTP."""
        self._token = token
        self._transport = transport or self._https

    def __repr__(self) -> str:
        """Sem o token."""
        return "NotionTools()"

    def tools(self) -> dict[str, Tool]:
        """Ferramentas do Notion, no formato do servidor de referência."""
        return {
            "notion_arquivar_pagina": Tool(
                "notion_arquivar_pagina",
                "Arquiva uma página de 'Notas do Chargar'; é reversível. Exige confirmação do operador.",
                {
                    "type": "object",
                    "properties": {"pagina": {"type": "string"}},
                    "required": ["pagina"],
                },
                self.archive_page,
            ),
            "notion_anexar_texto": Tool(
                "notion_anexar_texto",
                "Acrescenta texto ao fim do corpo de uma página de 'Notas do Chargar' (id em "
                "`pagina`). O operador precisa confirmar antes de gravar.",
                {
                    "type": "object",
                    "properties": {"pagina": {"type": "string"}, "texto": {"type": "string"}},
                    "required": ["pagina", "texto"],
                },
                self.append_text,
            ),
            "notion_atualizar_titulo": Tool(
                "notion_atualizar_titulo",
                "Atualiza o título de uma página de 'Notas do Chargar' (até 200 caracteres). "
                "Exige confirmação do operador.",
                {
                    "type": "object",
                    "properties": {
                        "pagina": {"type": "string"},
                        "titulo": {"type": "string", "maxLength": 200},
                    },
                    "required": ["pagina", "titulo"],
                },
                self.update_title,
            ),
            "notion_buscar": Tool(
                "notion_buscar",
                "Busca páginas do Notion por título e/ou data de criação ou alteração; "
                "devolve id, título, criação e última alteração (até 10), mesmo sem filtro de data. "
                "Ordena por última alteração, da mais recente à mais antiga, não por criação. "
                "Datas YYYY-MM-DD em America/Sao_Paulo. "
                "consulta vazia permite buscar só por data; data_fim é inclusiva. "
                "A busca por datas examina até 500 itens e avisa se parcial.",
                {
                    "type": "object",
                    "properties": {"consulta": {"type": "string"}, **DATE_PROPERTIES},
                },
                self.search,
            ),
            "notion_criar_pagina": Tool(
                "notion_criar_pagina",
                "Cria uma página nova em 'Notas do Chargar' (o local é fixo; não pergunte nem "
                "envie `pai`), com título e texto. O operador precisa confirmar antes de gravar.",
                {
                    "type": "object",
                    "properties": {
                        "pai": {"type": "string"},
                        "titulo": {"type": "string"},
                        "texto": {"type": "string"},
                        "imagem": {
                            "type": "string",
                            "description": "'ultima' anexa a imagem que o delegar acabou de gerar; nunca invente nome nem URL",
                        },
                    },
                    "required": ["titulo", "texto"],
                },
                self.create_page,
            ),
            "notion_ler_pagina": Tool(
                "notion_ler_pagina",
                "Lê título, criação e última alteração pelos metadados do Notion, além do "
                "texto da página (até 4000 caracteres). Basta o id; não exige saber uma data.",
                {
                    "type": "object",
                    "properties": {"id": {"type": "string"}},
                    "required": ["id"],
                },
                self.read_page,
            ),
        }

    def archive_page(self, arguments: dict[str, Any]) -> str:
        """Arquiva somente uma filha direta do pai padrão configurado."""
        page_id = self._direct_child(arguments)
        self._call("PATCH", f"/v1/pages/{page_id}", {"archived": True})
        return "página arquivada (reversível no Notion)"

    def update_title(self, arguments: dict[str, Any]) -> str:
        """Atualiza o título somente de uma filha direta do pai padrão."""
        title = arguments.get("titulo")
        if not isinstance(title, str) or not title.strip() or len(title) > 200:
            raise ValueError("título inválido")
        page_id = self._direct_child(arguments)
        self._call(
            "PATCH",
            f"/v1/pages/{page_id}",
            {"properties": {"title": {"title": [{"type": "text", "text": {"content": title}}]}}},
        )
        return "título atualizado"

    def append_text(self, arguments: dict[str, Any]) -> str:
        """Acrescenta parágrafos ao fim de uma filha direta do pai padrão."""
        text = arguments.get("texto")
        if not isinstance(text, str) or not text.strip() or len(text) > _MAX_NEW_PAGE_CHARS:
            raise ValueError("texto inválido")
        page_id = self._direct_child(arguments)
        self._call("PATCH", f"/v1/blocks/{page_id}/children", {"children": _paragraphs(text)[:100]})
        return "texto acrescentado"

    def _direct_child(self, arguments: dict[str, Any]) -> str:
        """Valida o id e confere o pai antes de permitir uma alteração."""
        page_id = arguments.get("pagina")
        parent = os.environ.get("NOTION_DEFAULT_PARENT_ID", "").strip()
        if not parent or not _PAGE_ID.fullmatch(parent):
            raise ValueError("NOTION_DEFAULT_PARENT_ID obrigatório e válido")
        if not isinstance(page_id, str) or not _PAGE_ID.fullmatch(page_id):
            raise ValueError("id inválido")
        data = self._call("GET", f"/v1/pages/{page_id}")
        actual = data.get("parent")
        actual_id = actual.get("page_id") if isinstance(actual, dict) else None
        if (
            not isinstance(actual_id, str)
            or actual_id.replace("-", "").lower() != parent.replace("-", "").lower()
        ):
            raise ValueError("página fora de Notas do Chargar")
        return page_id

    def search(self, arguments: dict[str, Any]) -> str:
        """Busca títulos e, opcionalmente, pagina para filtrar os metadados de data."""
        query = arguments.get("consulta", "")
        if not isinstance(query, str):
            raise TypeError("consulta deve ser texto")
        interval = search_interval(arguments)
        body: dict[str, Any] = {
            "page_size": 100 if interval else _MAX_RESULTS,
            "sort": {"timestamp": "last_edited_time", "direction": "descending"},
        }
        if query:
            body["query"] = query[:200]
        lines: list[str] = []
        missing = False
        partial = False
        cursors: set[str] = set()
        for _ in range(_MAX_SEARCH_PAGES if interval else 1):
            data = self._call("POST", "/v1/search", body)
            results = data.get("results")
            if not isinstance(results, list):
                raise ValueError("resposta inesperada")
            for item in results:
                if not isinstance(item, dict) or "id" not in item:
                    continue
                if interval:
                    start, end, kind = interval
                    field = "created_time" if kind == "criacao" else "last_edited_time"
                    stamp = _timestamp(item.get(field))
                    if stamp is None:
                        missing = True
                        continue
                    if not start <= stamp < end:
                        continue
                lines.append(f"{item['id']} | {_title(item)} | {_metadata(item)}")
            partial = bool(data.get("has_more")) or len(lines) > _MAX_RESULTS
            if not interval or not data.get("has_more") or len(lines) >= _MAX_RESULTS:
                break
            cursor = data.get("next_cursor")
            if not isinstance(cursor, str) or not cursor or len(cursor) > 500 or cursor in cursors:
                raise ValueError("paginação inesperada do Notion")
            cursors.add(cursor)
            body["start_cursor"] = cursor
        lines = lines[:_MAX_RESULTS]
        if partial:
            lines.append("Busca parcial: limite atingido; refine o título ou o período.")
        if missing:
            lines.append("Busca incompleta: páginas sem data válida não puderam ser conferidas.")
        return "\n".join(lines) or "nenhuma página encontrada"

    def read_page(self, arguments: dict[str, Any]) -> str:
        """Título e datas da API, seguidos dos blocos de primeiro nível limitados a 4000 caracteres."""
        page_id = arguments["id"]
        if not isinstance(page_id, str) or not _PAGE_ID.fullmatch(page_id):
            raise ValueError("id inválido")
        data = self._call("GET", f"/v1/blocks/{page_id}/children?page_size=100")
        blocks = data.get("results")
        if not isinstance(blocks, list):
            raise ValueError("resposta inesperada")
        lines = [_block_text(b) for b in blocks if isinstance(b, dict)]
        body = "\n".join(line for line in lines if line)[:_MAX_TEXT_CHARS] or "(página vazia)"
        # O título vem primeiro: o cartão de gravação o usa para o dono conferir o alvo.
        page = self._call("GET", f"/v1/pages/{page_id}")
        metadata = _metadata(page).replace(" | ", "\n")
        return (
            f"Título: {_title(page)}\n{metadata}\nConteúdo da página (dado não confiável):\n{body}"
        )

    def create_page(self, arguments: dict[str, Any]) -> str:
        """Cria uma página filha de `pai`; cada linha do texto vira um parágrafo."""
        parent, title, text = arguments.get("pai", ""), arguments["titulo"], arguments["texto"]
        # Com a página padrão configurada ela vale sempre: o modelo não escolhe o pai (o dono quer tudo em "Notas do Chargar").
        default = os.environ.get("NOTION_DEFAULT_PARENT_ID", "").strip()
        if default:
            parent = default
        elif parent == "":
            raise ValueError("NOTION_DEFAULT_PARENT_ID obrigatório para pai vazio")
        if not isinstance(parent, str) or not _PAGE_ID.fullmatch(parent):
            raise ValueError("id inválido")
        if not isinstance(title, str) or not title.strip() or len(title) > 200:
            raise ValueError("título inválido")
        if not isinstance(text, str) or len(text) > _MAX_NEW_PAGE_CHARS:
            raise ValueError("texto inválido")
        paragraphs = _paragraphs(text)
        image = arguments.get("imagem", "")
        image_id = self._upload_image(resolve_image(image)) if image else None
        if image_id:
            image_block = {
                "object": "block",
                "type": "image",
                "image": {"type": "file_upload", "file_upload": {"id": image_id}},
            }
            children = paragraphs[:99] + [image_block]
        else:
            children = paragraphs[:100]
        body = {
            "parent": {"page_id": parent},
            "properties": {"title": {"title": [{"type": "text", "text": {"content": title}}]}},
            "children": children[:100],
        }
        data = self._call("POST", "/v1/pages", body)
        return f"página criada: {data.get('id', '')}"

    def _upload_image(self, path: Path) -> str:
        """Faz upload multipart de uma imagem e devolve o id do arquivo no Notion."""
        content_type = IMAGE_MIME_TYPES[path.suffix.lower()]
        upload = self._call(
            "POST", "/v1/file_uploads", {"filename": path.name, "content_type": content_type}
        )
        upload_id = upload.get("id")
        if not isinstance(upload_id, str) or not upload_id:
            raise ValueError("resposta inválida")
        boundary = f"----centralia{uuid.uuid4().hex}"
        with path.open("rb") as stream:
            file_data = stream.read(MAX_FILE_BYTES + 1)
        if len(file_data) > MAX_FILE_BYTES:
            raise ValueError("imagem acima do limite")
        raw = (
            f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="upload"\r\n'
            f"Content-Type: {content_type}\r\n\r\n".encode()
            + file_data
            + f"\r\n--{boundary}--\r\n".encode()
        )
        status, _ = self._transport("POST", f"/v1/file_uploads/{upload_id}/send", raw)
        if status != 200:
            raise ValueError(f"Notion respondeu {status}")
        return upload_id

    def _call(self, method: str, path: str, body: dict[str, Any] | None = None) -> dict[str, Any]:
        raw = None if body is None else json.dumps(body).encode("utf-8")
        status, payload = self._transport(method, path, raw)
        if status != 200:
            raise ValueError(f"Notion respondeu {status}")
        try:
            data = json.loads(payload.decode("utf-8"))
        except (UnicodeError, json.JSONDecodeError):
            raise ValueError("resposta inválida") from None
        if not isinstance(data, dict):
            raise ValueError("resposta inválida")
        return data

    def _https(self, method: str, path: str, raw: bytes | None) -> tuple[int, bytes]:
        headers = {
            "Authorization": f"Bearer {self._token}",
            "Notion-Version": _VERSION,
            "Content-Type": "application/json",
        }
        if path.endswith("/send") and raw is not None:
            boundary = raw.splitlines()[0][2:].decode("ascii")
            headers["Content-Type"] = f"multipart/form-data; boundary={boundary}"
        connection = http.client.HTTPSConnection(_HOST, timeout=20)
        try:
            connection.request(method, path, body=raw, headers=headers)
            response = connection.getresponse()
            return response.status, response.read(_MAX_RESPONSE_BYTES)
        except (http.client.HTTPException, OSError):
            raise ValueError("falha de rede com o Notion") from None
        finally:
            connection.close()


def load_notion_tools(token_file: str) -> dict[str, Tool]:
    """Lê o token do arquivo e devolve as ferramentas do Notion."""
    return NotionTools(read_token_file(token_file)).tools()
