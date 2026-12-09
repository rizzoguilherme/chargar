"""Montagem do contexto enviado ao executor local, com orçamento em bytes."""

from __future__ import annotations

from pathlib import Path

from central_ia.local_agent import ensure_safe


def load_rules(skills_dir: Path) -> str:
    """Carrega as regras de todos os subdiretórios que contenham `SKILL.md`.

    A ordem de inclusão segue a ordem alfabética dos nomes dos subdiretórios.
    Cada skill é inserida como:

        ## <nome_da_subpasta>
        <conteúdo>

    Se *skills_dir* não existir, estiver vazio ou nenhuma subpasta tiver
    `SKILL.md`, devolve uma string vazia.
    """
    if not skills_dir.is_dir():
        return ""

    entries: list[Path] = sorted(
        [p for p in skills_dir.iterdir() if p.is_dir()], key=lambda p: p.name
    )
    blocks: list[str] = []

    for sub in entries:
        skill_md = sub / "SKILL.md"
        if skill_md.is_file():
            try:
                content = skill_md.read_text(encoding="utf-8")
            except OSError:
                continue
            blocks.append(f"## {sub.name}\n{content}")

    return "\n\n".join(blocks) if blocks else ""


def build_context(
    *,
    rules: str,
    objective: str,
    corrections: list[str],
    decisions: list[str],
    budget_bytes: int,
) -> str:
    """Constrói o contexto que será enviado ao executor local.

    O texto resultante inclui as seções na seguinte ordem:

    1. ``# Regras`` – sempre presente;
    2. ``# Objetivo`` – sempre presente;
    3. ``# Correções pendentes`` – se houver itens;
    4. ``# Decisões recentes`` – se houver itens.

    Se o conteúdo completo exceder *budget_bytes*, ele é truncado a partir
    das decisões mais antigas; só depois de esgotar toda a lista de
    decisões, as correções mais antigas são removidas.  Nenhum item é cortado
    ao meio – se um item não cabe, ele e todos os anteriores a ele são
    descartados.

    Se o conjunto essencial (regras + objetivo) já não cabe no orçamento,
    :class:`ValueError` é levantado.
    """

    def _assemble(dec_list: list[str], corr_list: list[str]) -> str:
        parts = [
            f"# Regras\n{rules}",
            f"# Objetivo\n{objective}",
        ]

        if corr_list:
            corr_body = "\n".join(f"- {c}" for c in corr_list)
            parts.append(f"# Correções pendentes\n{corr_body}")

        if dec_list:
            dec_body = "\n".join(f"- {d}" for d in dec_list)
            parts.append(f"# Decisões recentes\n{dec_body}")

        return "\n\n".join(parts)

    full_text = _assemble(decisions, corrections)

    ensure_safe(full_text)

    essential_text = _assemble([], [])
    essential_len = len(essential_text.encode("utf-8"))
    if essential_len > budget_bytes:
        raise ValueError("Orçamento insuficiente para regras e objetivo")

    full_len = len(full_text.encode("utf-8"))
    if full_len <= budget_bytes:
        return full_text

    decisions_list = list(decisions)
    corrections_list = list(corrections)

    while decisions_list:
        decisions_list.pop(0)
        text_try = _assemble(decisions_list, corrections_list)
        if len(text_try.encode("utf-8")) <= budget_bytes:
            return text_try

    while corrections_list:
        corrections_list.pop(0)
        text_try = _assemble([], corrections_list)
        if len(text_try.encode("utf-8")) <= budget_bytes:
            return text_try

    return essential_text
