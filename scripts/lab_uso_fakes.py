"""Backends falsos e determinísticos do laboratório de uso (Notion em memória, cofre sintético).

Tudo é sintético: nenhum dado real, nenhuma rede. O `NotionTools` e o `ObsidianTools` reais rodam
sobre estes backends, então o contrato das ferramentas é o de produção.
"""

from __future__ import annotations

import json
import re
import uuid
from pathlib import Path
from typing import Any

PAI_ID = "a" * 32


class ModeloRoteirizado:
    """Modelo falso: devolve respostas fixas, sem rede."""

    last_model = "roteirizado"
    last_usage = None

    def __init__(self, respostas: list[str]) -> None:
        self.respostas = list(respostas)
        self.chamadas: list[list[dict[str, Any]]] = []

    def complete_message(self, messages: list[dict[str, Any]], tools: Any = None) -> dict[str, Any]:
        """Devolve a próxima resposta roteirizada, guardando as mensagens recebidas."""
        self.chamadas.append(messages)
        return {"content": self.respostas.pop(0)}

    def complete(self, messages: list[dict[str, Any]]) -> str:
        """Versão só-texto de `complete_message`."""
        return self.complete_message(messages)["content"]


def _texto(partes: list[dict[str, Any]]) -> str:
    return "".join(p.get("text", {}).get("content", "") for p in partes)


class FakeNotion:
    """API do Notion mínima em memória, no formato `Transport` do `NotionTools`."""

    def __init__(self) -> None:
        """Começa vazio; `erro_status` força a próxima chamada a falhar com esse HTTP."""
        self.paginas: dict[str, dict[str, Any]] = {}
        self.erro_status: int | None = None

    def adicionar_pagina(self, titulo: str, texto: str = "", pai: str = PAI_ID) -> str:
        """Cria uma página direto (preparo de cenário) e devolve o id."""
        pid = uuid.uuid4().hex
        blocos = [{"type": "paragraph", "texto": linha} for linha in texto.splitlines() if linha]
        self.paginas[pid] = {"id": pid, "pai": pai, "titulo": titulo, "blocos": blocos}
        self.paginas[pid]["archived"] = False
        return pid

    def transport(self, method: str, path: str, raw: bytes | None) -> tuple[int, bytes]:
        """Atende as rotas que o `NotionTools` usa; 404 para o resto."""
        if self.erro_status is not None:
            status, self.erro_status = self.erro_status, None
            return status, b"{}"
        body = json.loads(raw) if raw else {}
        rota = path.split("?")[0]
        if method == "POST" and rota == "/v1/pages":
            titulo = _texto(body["properties"]["title"]["title"])
            blocos = [
                {"type": "paragraph", "texto": _texto(b["paragraph"]["rich_text"])}
                for b in body.get("children", [])
                if b.get("type") == "paragraph"
            ]
            pid = self.adicionar_pagina(titulo, pai=body["parent"]["page_id"])
            self.paginas[pid]["blocos"] = blocos
            return 200, json.dumps({"id": pid}).encode()
        if method == "POST" and rota == "/v1/search":
            termo = str(body.get("query", "")).lower()
            achados = [
                self._json(p)
                for p in self.paginas.values()
                if not p["archived"] and termo in p["titulo"].lower()
            ]
            return 200, json.dumps({"results": achados[: body.get("page_size", 10)]}).encode()
        achou = re.fullmatch(r"/v1/(pages|blocks)/([0-9a-f]{32}|[0-9a-f-]{36})(/children)?", rota)
        pagina = self.paginas.get(achou.group(2).replace("-", "")) if achou else None
        if pagina is None:
            return 404, b"{}"
        if achou.group(1) == "blocks" and method == "GET":
            blocos = [self._bloco(b) for b in pagina["blocos"]]
            return 200, json.dumps({"results": blocos}).encode()
        if method == "GET":
            return 200, json.dumps(self._json(pagina)).encode()
        if method == "PATCH":
            if body.get("archived") is True:
                pagina["archived"] = True
            if "properties" in body:
                pagina["titulo"] = _texto(body["properties"]["title"]["title"])
            return 200, json.dumps(self._json(pagina)).encode()
        return 404, b"{}"

    @staticmethod
    def _bloco(bloco: dict[str, Any]) -> dict[str, Any]:
        parte = [{"plain_text": bloco["texto"]}]
        return {"type": "paragraph", "paragraph": {"rich_text": parte}}

    @staticmethod
    def _json(pagina: dict[str, Any]) -> dict[str, Any]:
        titulo = [{"plain_text": pagina["titulo"]}]
        return {
            "id": pagina["id"],
            "archived": pagina["archived"],
            "parent": {"page_id": pagina["pai"]},
            "properties": {"title": {"type": "title", "title": titulo}},
        }


def criar_cofre(raiz: Path) -> Path:
    """Cria um cofre Obsidian sintético (pastas, frontmatter, wikilinks) e devolve a raiz."""
    notas = {
        "Diário/2026-11-03.md": "---\ntags: [diario]\n---\nDia calmo. Ver [[Projetos/Horta]].\n",
        "Projetos/Horta.md": "---\ntags: [projeto]\n---\n# Horta\nPlantar manjericão. Ver [[Receitas/Pesto]].\n",
        "Receitas/Pesto.md": "# Pesto\nManjericão, alho, azeite e castanha. Rende 4 porções.\n",
        "Ideias/Título muito longo para testar o limite de nomes de arquivo em notas.md": "ideia\n",
    }
    for relativo, conteudo in notas.items():
        arquivo = raiz / relativo
        arquivo.parent.mkdir(parents=True, exist_ok=True)
        arquivo.write_text(conteudo, encoding="utf-8")
    return raiz
