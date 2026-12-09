"""Memória compartilhada entre `agentmemory` (PC), Jarvis e o RAG da e5 (`bge-m3`).

Fornece:
1. Filtro de privacidade (`is_safe_for_cloud`) para impedir envio de segredos, `.env`, CPF/CNPJ
   ou notas marcadas como privadas para a VM na nuvem.
2. Exportação *append-only* (`export_memories_to_markdown`) em Markdown pronto para o índice
   `rag.py` da e5 via `scripts/sincronizar-cofre.ps1`.
3. `FilteredToolProvider` e `CompositeToolProvider` para expor apenas as ferramentas essenciais do
   `agentmemory` no `chargar_local` sem poluir o contexto do modelo local.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import re
from typing import Any, Protocol

_SAFE_ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,80}$")
_SENSITIVE_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\b\d{3}\.\d{3}\.\d{3}-\d{2}\b"),  # CPF
    re.compile(r"\b\d{2}\.\d{3}\.\d{3}/\d{4}-\d{2}\b"),  # CNPJ
    re.compile(r"(?:^|[\s/\\])\.env(?:\b|[/\\])", re.IGNORECASE),
    re.compile(r"\b(?:sk-|ghp_|AIza|xox[baprs]-)[A-Za-z0-9_-]{12,}\b"),
    re.compile(r"-----BEGIN [A-Z ]+PRIVATE KEY-----"),
    re.compile(r"(?:#privado|\[privado\])", re.IGNORECASE),
)

DEFAULT_AGENTMEMORY_TOOLS: frozenset[str] = frozenset(
    {
        "memory_recall",
        "memory_save",
        "memory_lesson_recall",
        "memory_lesson_save",
    }
)


class ToolProvider(Protocol):
    """Contrato de provedor de ferramentas OpenAI-compatível."""

    def definitions(self) -> list[dict[str, Any]]:
        """Retorna as definições de ferramentas."""

    def call(self, name: str, arguments: dict[str, Any]) -> str:
        """Executa uma ferramenta."""


@dataclass(frozen=True)
class MemoryRecord:
    """Registro normalizado de memória de longo prazo para exportação *append-only*."""

    memory_id: str
    title: str
    content: str
    tags: tuple[str, ...] = ()
    origin: str = "pc"
    created_at: str = ""


def is_safe_for_cloud(text: str) -> bool:
    """Retorna ``True`` apenas se ``text`` não contiver segredos, CPF/CNPJ, `.env` ou `#privado`."""
    if not text or not text.strip():
        return False
    return not any(pattern.search(text) for pattern in _SENSITIVE_PATTERNS)


def export_memories_to_markdown(records: list[MemoryRecord], dest_dir: Path) -> list[Path]:
    """Exporta registros seguros para ``dest_dir/<id>.md`` em modo *append-only* (idempotente)."""
    dest_dir.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    for rec in records:
        if not _SAFE_ID_RE.fullmatch(rec.memory_id):
            continue
        if "privado" in {t.strip().lower() for t in rec.tags}:
            continue
        combined = f"{rec.title}\n{rec.content}"
        if not is_safe_for_cloud(combined):
            continue
        target = dest_dir / f"{rec.memory_id}.md"
        if target.exists():
            continue
        tags_line = ", ".join(rec.tags) if rec.tags else "geral"
        body = (
            f"# {rec.title}\n\n"
            f"- origem: {rec.origin}\n"
            f"- criado_em: {rec.created_at or 'desconhecido'}\n"
            f"- tags: {tags_line}\n\n"
            f"{rec.content.strip()}\n"
        )
        target.write_text(body, encoding="utf-8")
        written.append(target)
    return written


class FilteredToolProvider:
    """Expõe apenas um subconjunto explícito de ferramentas de um provedor MCP."""

    def __init__(self, inner: ToolProvider, allowed: set[str] | frozenset[str]) -> None:
        self._inner = inner
        self._allowed = frozenset(allowed)

    def definitions(self) -> list[dict[str, Any]]:
        """Retorna apenas as definições cujos nomes estão em `allowed`."""
        return [
            item
            for item in self._inner.definitions()
            if item.get("function", {}).get("name") in self._allowed
        ]

    def call(self, name: str, arguments: dict[str, Any]) -> str:
        """Executa apenas ferramentas permitidas."""
        if name not in self._allowed:
            return f"Erro: ferramenta '{name}' não habilitada neste perfil."
        return self._inner.call(name, arguments)


class CompositeToolProvider:
    """Agrega múltiplos `ToolProvider` roteando cada chamada pelo nome da ferramenta."""

    def __init__(self, providers: list[ToolProvider]) -> None:
        self._providers = providers

    def definitions(self) -> list[dict[str, Any]]:
        """Concatena definições de todos os provedores sem duplicar nomes."""
        seen: set[str] = set()
        merged: list[dict[str, Any]] = []
        for provider in self._providers:
            for item in provider.definitions():
                name = str(item.get("function", {}).get("name") or "")
                if name and name not in seen:
                    seen.add(name)
                    merged.append(item)
        return merged

    def call(self, name: str, arguments: dict[str, Any]) -> str:
        """Despacha para o primeiro provedor que anuncia `name`."""
        for provider in self._providers:
            names = {str(d.get("function", {}).get("name") or "") for d in provider.definitions()}
            if name in names:
                return provider.call(name, arguments)
        return f"Erro: ferramenta '{name}' não encontrada."
