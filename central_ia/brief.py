"""central_ia.brief

Verificador de brief de tarefa.  Ele garante que um brief em Markdown
siga o formato exigido, não exceda o número máximo de tokens e que
conteúdo interno sensível seja marcado correpondentemente.
"""

from __future__ import annotations

import math
import re
from typing import List

from central_ia.usage import KINDS
from central_ia.local_agent import ensure_safe, SensitiveContentError

__all__: list[str] = ["MAX_TOKENS", "estimate_tokens", "check_brief"]

# Máximo de tokens permitido no brief
MAX_TOKENS = 6000


def estimate_tokens(text: str) -> int:
    """Estima o número de tokens do texto.

    A estimativa é ``ceil(len(text) / 4)``.  Se ``text`` for vazio,
    devolve ``0``.
    """
    return math.ceil(len(text) / 4) if text else 0


def check_brief(text: str, *, max_tokens: int = MAX_TOKENS) -> list[str]:
    """Valida um brief de tarefa.

    Retorna uma lista de mensagens de erro em português.  Se a lista
    estiver vazia, o brief está correto.  Todos os erros encontrados
    são reportados, não apenas o primeiro.
    """
    problemas: List[str] = []

    # ---------- tipo ----------
    tipo_match = re.search(r"^\s*tipo:\s*(\S+)", text, flags=re.MULTILINE)
    if not tipo_match:
        problemas.append("tipo ausente")
    else:
        tipo_val = tipo_match.group(1)
        if tipo_val not in KINDS:
            problemas.append("tipo inválido")

    # ---------- sensibilidade ----------
    sens_match = re.search(r"^\s*sensibilidade:\s*(\S+)", text, flags=re.MULTILINE)
    if not sens_match:
        problemas.append("sensibilidade ausente")
    else:
        sens_val = sens_match.group(1)
        if sens_val not in ("publica", "interna"):
            problemas.append("sensibilidade inválida")

    # ---------- seções obrigatórias ----------
    required_sections = ["## Objetivo", "## Arquivos", "## Pronto quando"]
    for sect in required_sections:
        if not re.search(r"^\s*" + re.escape(sect), text, flags=re.MULTILINE):
            problemas.append(f"{sect[3:].strip()} ausente")

    # ---------- tokens ----------
    tokens = estimate_tokens(text)
    if tokens > max_tokens:
        problemas.append(f"tokens estimados {tokens} excedem {max_tokens}")

    # ---------- dados sensíveis ----------
    try:
        ensure_safe(text)
    except SensitiveContentError:
        problemas.append("dado sensível no brief")

    return problemas
