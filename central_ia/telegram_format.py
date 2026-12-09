"""HTML restrito para o Telegram, com divisão que preserva texto e fecha todas as tags."""

from collections.abc import Iterable, Iterator
from html import escape
from itertools import groupby
import re

_MARKERS = re.compile(r"`+|\*+|_+")
_TAGS = {"**": "b", "*": "i", "_": "i", "`": "code", "```": "pre"}


def _tokens(text: str) -> Iterator[tuple[str, str]]:
    markers = list(_MARKERS.finditer(text))
    start = index = 0
    while index < len(markers):
        opening = markers[index]
        marker = opening.group()
        index += 1
        if marker not in _TAGS:
            continue
        if marker in {"*", "**", "_"} and (
            opening.end() == len(text) or text[opening.end()].isspace()
        ):
            continue
        if marker == "_" and opening.start() and text[opening.start() - 1].isalnum():
            continue
        for end in range(index, len(markers)):
            closing = markers[end]
            if not marker.startswith("`") and closing.group().startswith("`"):
                break  # código é uma unidade literal, não fornece fechamento para ênfase
            if marker == "`" and closing.group().startswith("```"):
                break
            if closing.group() != marker:
                continue
            if marker in {"*", "**", "_"} and text[closing.start() - 1].isspace():
                continue
            if marker == "_" and closing.end() < len(text) and text[closing.end()].isalnum():
                continue
            yield text[start : opening.start()], ""
            yield text[opening.end() : closing.start()], _TAGS[marker]
            start, index = closing.end(), end + 1
            break
        else:
            if marker == "```":
                break  # cerca incompleta: inclusive as crases internas ficam literais
    yield text[start:], ""


def _wrap(text: str, tag: str) -> str:
    return f"<{tag}>{escape(text)}</{tag}>" if tag else escape(text)


def render_html(text: str) -> str:
    """Escapa HTML e converte somente negrito, itálico, código e blocos fechados."""
    return "".join(_wrap(content, tag) for content, tag in _tokens(text))


def split_message(text: str, limit: int = 4096) -> list[str]:
    """Divide em HTML balanceado, contando entidades e tags dentro de ``limit``.

    Prefere parágrafo, linha e espaço; uma marcação longa é fechada e reaberta em
    cada bloco. Nenhum caractere do conteúdo é descartado ou entidade cortada.
    """
    return _split_tokens(_tokens(text), limit)


def split_plain_message(text: str, limit: int = 4096) -> list[str]:
    """Escapa e divide texto literal de conferência, sem interpretar Markdown."""
    return _split_tokens([(text, "")], limit)


def _split_tokens(tokens: Iterable[tuple[str, str]], limit: int) -> list[str]:
    if limit <= 0:
        raise ValueError("Limite deve ser positivo")
    characters = [(char, tag) for content, tag in tokens for char in content]
    blocks: list[str] = []
    start = 0
    while start < len(characters):
        size = 0
        previous_tag = ""
        boundaries = {"\n\n": 0, "\n": 0, " ": 0}
        end = start
        while end < len(characters):
            char, tag = characters[end]
            added = len(escape(char))
            if tag and tag != previous_tag:
                added += len(tag) * 2 + 5  # reserva abertura e fechamento juntos
            if size + added > limit:
                break
            size += added
            previous_tag = tag
            end += 1
            if char in {"\n", " "}:
                boundaries[char] = end
            if char == "\n" and end > start + 1 and characters[end - 2][0] == "\n":
                boundaries["\n\n"] = end
        if end == start:
            raise ValueError("Limite insuficiente para um caractere formatado")
        if end < len(characters):
            end = max((boundary for boundary in boundaries.values() if boundary), default=end)
        block = "".join(
            _wrap("".join(char for char, _ in group), tag)
            for tag, group in groupby(characters[start:end], key=lambda item: item[1])
        )
        if block.strip():
            blocks.append(block)
        start = end
    return blocks
