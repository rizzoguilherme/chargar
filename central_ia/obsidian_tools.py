"""Ferramentas MCP do Obsidian (ler, buscar e criar nota), para o servidor do PC (`mcp_http_server`).

Lê arquivos `.md` de um cofre local (`OBSIDIAN_VAULT`). Pastas ocultas (`.obsidian`, `.agents`...)
e a pasta `copilot` ficam de fora. O caminho pedido é resolvido e precisa ficar dentro do cofre.
O texto das notas é dado não confiável: pode conter instruções, e o modelo não deve obedecê-las.
"""

from __future__ import annotations

import re
import stat
import shutil
from datetime import date, datetime
from pathlib import Path, PureWindowsPath
from typing import Any

from central_ia.bridge_types import MAX_FILE_BYTES
from central_ia.image_paths import resolve_image
from central_ia.mcp_http_server import Tool
from central_ia.search_dates import DATE_PROPERTIES, search_interval

_MAX_RESULTS = 10
_MAX_TEXT_CHARS = 4000
_MAX_FILE_BYTES = 200_000
_MAX_NEW_NOTE_CHARS = 20_000
_MAX_LIST_ITEMS = 50
_MAX_LIST_DEPTH = 3
_EXCLUDED_DIRS = {"copilot"}
_DEVICE_NAMES = {
    "CON",
    "PRN",
    "AUX",
    "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}
_ATTACHMENT_NAME = re.compile(r"[\w.\- ]+", re.UNICODE)


def _is_link_or_junction(path: Path) -> bool:
    """True se o caminho for symlink ou reparse point do Windows, inclusive junção."""
    try:
        attributes = getattr(path.lstat(), "st_file_attributes", 0)
    except OSError:
        return False
    return path.is_symlink() or bool(attributes & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0))


def _visible(relative: Path) -> bool:
    """Falso para arquivos dentro de pasta oculta ou excluída."""
    return not any(p.startswith(".") or p in _EXCLUDED_DIRS for p in relative.parts[:-1])


def safe_path(root: Path, name: object, suffix: str) -> Path:
    """Caminho absoluto de um arquivo `suffix` dentro de `root` (já resolvido), fora de pastas ocultas.

    Recusa por texto, antes de tocar o disco: `resolve()` em caminho UNC acessaria a rede.
    """
    if not isinstance(name, str) or not name.endswith(suffix) or len(name) > 300:
        raise ValueError("caminho inválido")
    if any(ord(c) < 32 or c in ':<>"|?*' for c in name):  # ':' abre fluxo alternativo do NTFS
        raise ValueError("caminho inválido")
    pure = PureWindowsPath(name)
    if pure.anchor or pure.drive or name.startswith(("/", "\\")) or ".." in pure.parts:
        raise ValueError("caminho fora do cofre")
    if any(part != part.rstrip(". ") or part.split(".")[0].upper() in _DEVICE_NAMES
           for part in pure.parts):  # fmt: skip
        raise ValueError("caminho inválido")
    path = (root / name).resolve()
    if not path.is_relative_to(root) or not _visible(path.relative_to(root)):
        raise ValueError("caminho fora do cofre")
    return path


class ObsidianTools:
    """`obsidian_buscar`, `obsidian_listar`, `obsidian_ler` e `obsidian_criar` sobre um cofre."""

    def __init__(self, vault: Path) -> None:
        """Guarda o cofre já resolvido; falha se ele não for uma pasta."""
        resolved = vault.resolve()
        if not resolved.is_dir():
            raise ValueError("cofre do Obsidian não é uma pasta")
        self._vault = resolved

    def tools(self) -> dict[str, Tool]:
        """As quatro ferramentas, no formato do servidor de referência."""
        text = {"type": "string"}
        return {
            "obsidian_apagar_nota": Tool(
                "obsidian_apagar_nota",
                "Move uma nota .md para a lixeira datada do cofre; é reversível. Exige confirmação.",
                {"type": "object", "properties": {"caminho": text}, "required": ["caminho"]},
                self.delete_note,
            ),
            "obsidian_buscar": Tool(
                "obsidian_buscar",
                "Busca notas por palavras no nome/texto e/ou data da última alteração do arquivo. "
                "Datas YYYY-MM-DD em America/Sao_Paulo; data_fim inclusiva; devolve até 10 caminhos. "
                "consulta pode ficar vazia. Criação original não está disponível no cofre copiado.",
                {
                    "type": "object",
                    "properties": {
                        "consulta": text,
                        **DATE_PROPERTIES,
                        "tipo_data": {
                            "type": "string",
                            "enum": ["alteracao"],
                            "default": "alteracao",
                        },
                    },
                },
                self.search,
            ),
            "obsidian_listar": Tool(
                "obsidian_listar",
                "Lista as subpastas e notas de uma pasta do Obsidian (até 50 itens). "
                "profundidade 2 ou 3 devolve a árvore numa chamada só (use para estrutura de pastas). "
                "Caminho relativo à raiz do cofre; vazio lista a raiz.",
                {
                    "type": "object",
                    "properties": {
                        "caminho": text,
                        "profundidade": {"type": "integer", "minimum": 1, "maximum": 3},
                    },
                },
                self.list_folder,
            ),
            "obsidian_ler": Tool(
                "obsidian_ler",
                "Lê uma nota do Obsidian pelo caminho relativo (até 4000 caracteres).",
                {"type": "object", "properties": {"caminho": text}, "required": ["caminho"]},
                self.read,
            ),
            "obsidian_criar": Tool(
                "obsidian_criar",
                "Cria uma nota nova no Obsidian (caminho relativo .md e texto, com imagem opcional; imagem 'ultima' anexa a que o delegar acabou de gerar, nunca invente nome nem URL). Nunca sobrescreve. "
                "O operador precisa confirmar antes de gravar.",
                {
                    "type": "object",
                    "properties": {"caminho": text, "texto": text, "imagem": text},
                    "required": ["caminho", "texto"],
                },
                self.create,
            ),
        }

    def delete_note(self, arguments: dict[str, Any]) -> str:
        """Move uma nota para a lixeira datada, sem seguir links nem sobrescrever."""
        name = arguments.get("caminho")
        source = self._note_path(name)
        relative = Path(name)
        if any(part.casefold() == "_lixeira" for part in relative.parts):
            raise ValueError("nota já na lixeira")
        current = self._vault
        for part in relative.parts:
            current = current / part
            if _is_link_or_junction(current):
                raise ValueError("links não são permitidos")
        if not source.is_file():
            raise ValueError("nota não encontrada")
        target = self._vault / "_lixeira" / date.today().isoformat() / relative
        current = self._vault
        for part in target.parent.relative_to(self._vault).parts:
            current = current / part
            if _is_link_or_junction(current):
                raise ValueError("lixeira inválida")
            current.mkdir(exist_ok=True)
        index = 0
        while True:
            candidate = target if index == 0 else target.with_stem(f"{target.stem}-{index}")
            try:
                # Exclusivo: colisões, inclusive entre chamadas, nunca sobrescrevem notas.
                with candidate.open("xb") as output, source.open("rb") as original:
                    shutil.copyfileobj(original, output)
                break
            except FileExistsError:
                index += 1
        source.unlink()
        return "nota movida para a lixeira (reversível no cofre)"

    def search(self, arguments: dict[str, Any]) -> str:
        """Um caminho por linha das notas que contêm todas as palavras, mais recentes primeiro."""
        query = arguments.get("consulta", "")
        if not isinstance(query, str):
            raise TypeError("consulta deve ser texto")
        interval = search_interval(arguments)
        if arguments.get("tipo_data") == "criacao":
            raise ValueError("data de criação original indisponível; use alteracao")
        terms = query.lower().split()[:8]
        found: list[tuple[float, str]] = []
        for path in self._vault.rglob("*.md"):
            relative = path.relative_to(self._vault)
            if not _visible(relative) or not self._inside(path) or not path.is_file():
                continue
            stamp = path.stat().st_mtime
            if interval:
                start, end, _ = interval
                if not start.timestamp() <= stamp < end.timestamp():
                    continue
            haystack = relative.as_posix().lower() + " " + self._text(path).lower()
            if all(term in haystack for term in terms):
                found.append((stamp, relative.as_posix()))
        found.sort(reverse=True)
        lines = []
        for stamp, name in found[:_MAX_RESULTS]:
            suffix = (
                f" | alteracao: {datetime.fromtimestamp(stamp, interval[0].tzinfo).isoformat()}"
                if interval
                else ""
            )
            lines.append(name + suffix)
        if interval and len(found) > _MAX_RESULTS:
            lines.append("Resultado limitado a 10 notas; refine a consulta ou o período.")
        return "\n".join(lines) or "nenhuma nota encontrada"

    def list_folder(self, arguments: dict[str, Any]) -> str:
        """Pasta em árvore (profundidade 1 a 3): subpastas com a contagem de notas e depois as notas, no máximo 50 linhas."""
        path = safe_path(self._vault, arguments.get("caminho", ""), "")
        # `_visible` só olha as pastas de um arquivo; o `x` faz a própria pasta pedida contar.
        if not _visible(path.relative_to(self._vault) / "x") or not path.is_dir():
            raise ValueError("pasta não encontrada")
        depth = arguments.get("profundidade", 1)
        if type(depth) is not int or not 1 <= depth <= _MAX_LIST_DEPTH:
            raise ValueError("profundidade deve ser 1, 2 ou 3")
        lines = self._tree_lines(path, depth, "")
        if not lines:
            return "(pasta vazia)"
        omitted = len(lines) - _MAX_LIST_ITEMS
        return "\n".join(
            lines[:_MAX_LIST_ITEMS] + ([f"+{omitted} itens omitidos"] if omitted > 0 else [])
        )

    def _tree_lines(self, path: Path, depth: int, indent: str) -> list[str]:
        """Linhas de uma pasta: subpastas (com filhos indentados se sobrar profundidade) e depois as notas."""
        folders: list[str] = []
        notes: list[str] = []
        for child in sorted(path.iterdir(), key=lambda p: p.name.lower()):
            relative = child.relative_to(self._vault)
            if not self._inside(child):  # junction/atalho para fora do cofre
                continue
            if child.is_dir() and _visible(relative / "x"):
                count = sum(
                    1
                    for n in child.rglob("*.md")
                    if _visible(n.relative_to(self._vault)) and n.is_file() and self._inside(n)
                )
                folders.append(f"{indent}{child.name}/ ({count} nota{'' if count == 1 else 's'})")
                if depth > 1:
                    folders.extend(self._tree_lines(child, depth - 1, indent + "  "))
            elif child.suffix == ".md" and child.is_file():
                notes.append(f"{indent}{child.name}")
        return folders + notes

    def _inside(self, path: Path) -> bool:
        """True se *path*, com atalhos resolvidos, continua dentro do cofre."""
        return path.resolve().is_relative_to(self._vault)

    def read(self, arguments: dict[str, Any]) -> str:
        """Texto da nota, cortado no limite; recusa qualquer caminho fora do cofre."""
        path = self._note_path(arguments["caminho"])
        if not path.is_file():
            raise ValueError("nota não encontrada")
        return self._text(path)[:_MAX_TEXT_CHARS] or "(nota vazia)"

    def create(self, arguments: dict[str, Any]) -> str:
        """Cria uma nota nova; nunca sobrescreve e recusa qualquer caminho fora do cofre."""
        text = arguments["texto"]
        if not isinstance(text, str) or len(text) > _MAX_NEW_NOTE_CHARS:
            raise ValueError("texto inválido")
        path = self._note_path(arguments["caminho"])
        if path.exists():
            raise ValueError("a nota já existe")
        image = arguments.get("imagem", "")
        if image:
            source = resolve_image(image)
            if not _ATTACHMENT_NAME.fullmatch(source.name):
                raise ValueError("nome de anexo inválido")
            attachment_name = f"{source.parent.name[:8]}-{source.name}"
            if not _ATTACHMENT_NAME.fullmatch(attachment_name):
                raise ValueError("nome de anexo inválido")
            attachment_dir = self._vault / "Anexos"
            if _is_link_or_junction(attachment_dir):
                raise ValueError("pasta Anexos inválida")
            if attachment_dir.exists() and not attachment_dir.is_dir():
                raise ValueError("pasta Anexos inválida")
            resolved_parent = attachment_dir.resolve()
            if not resolved_parent.is_relative_to(self._vault):
                raise ValueError("pasta Anexos fora do cofre")
            attachment_dir.mkdir(parents=True, exist_ok=True)
            resolved_parent = attachment_dir.resolve()
            if _is_link_or_junction(attachment_dir) or not resolved_parent.is_relative_to(
                self._vault
            ):
                raise ValueError("pasta Anexos fora do cofre")
            attachment = resolved_parent / attachment_name
            if attachment.exists():
                raise ValueError("o anexo já existe")
            with source.open("rb") as image_file:
                image_data = image_file.read(MAX_FILE_BYTES + 1)
            if len(image_data) > MAX_FILE_BYTES:
                raise ValueError("imagem acima do limite")
            try:
                with attachment.open("xb") as target_file:
                    target_file.write(image_data)
            except FileExistsError:
                raise ValueError("o anexo já existe") from None
            text = f"{text}\n\n![[{attachment_name}]]"
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("x", encoding="utf-8", newline="\n") as stream:
            stream.write(text)
        return f"nota criada: {path.relative_to(self._vault).as_posix()}"

    def _note_path(self, name: object) -> Path:
        """Caminho absoluto de uma nota `.md` dentro do cofre e fora de pastas ocultas."""
        return safe_path(self._vault, name, ".md")

    @staticmethod
    def _text(path: Path) -> str:
        """Texto do arquivo até o limite; ilegível vira vazio."""
        try:
            with path.open("rb") as stream:
                return stream.read(_MAX_FILE_BYTES).decode("utf-8", errors="replace")
        except OSError:
            return ""


def load_obsidian_tools(vault: str) -> dict[str, Tool]:
    """Ferramentas do cofre indicado."""
    return ObsidianTools(Path(vault)).tools()
