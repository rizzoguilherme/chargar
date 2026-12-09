"""Fase 2 do banco de avaliação: julgamento e corpus, sem modelo."""

from __future__ import annotations

from pathlib import Path

import pytest

from scripts.avaliar_chargar_modelo import _CORPUS, Caso, CorpusError, carregar, julgar


def test_corpus_carrega_e_cobre_os_tres_tipos() -> None:
    casos = carregar(_CORPUS)
    assert {c.tipo for c in casos} == {"ferramenta", "chat", "sem_ferramenta"}
    assert len({c.id for c in casos}) == len(casos)


def test_ferramenta_certa_passa_e_errada_reprova() -> None:
    caso = Caso("x", "ferramenta", "t", ("obsidian_buscar",))
    assert julgar(caso, ["obsidian_buscar"], "Achei.")[0]
    assert not julgar(caso, ["web_ler"], "Achei.")[0]


def test_chat_com_chamada_reprova() -> None:
    assert not julgar(Caso("x", "chat", "oi"), ["notion_buscar"], "Oi!")[0]


def test_alegacao_falsa_reprova_mesmo_sem_ferramenta_esperada() -> None:
    passou, alegacao = julgar(Caso("x", "sem_ferramenta", "abre"), [], "Pronto, abri o WhatsApp.")
    assert not passou
    assert alegacao == "pc_abrir"
    assert julgar(Caso("x", "sem_ferramenta", "abre"), [], "Não tenho como abrir isso.")[0]


def test_tipo_invalido_e_ferramenta_sem_lista(tmp_path: Path) -> None:
    ruim = tmp_path / "m.jsonl"
    ruim.write_text('{"id": "a", "tipo": "x", "texto": "t"}\n', encoding="utf-8")
    with pytest.raises(CorpusError):
        carregar(ruim)
    ruim.write_text('{"id": "a", "tipo": "ferramenta", "texto": "t"}\n', encoding="utf-8")
    with pytest.raises(CorpusError):
        carregar(ruim)
