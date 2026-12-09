"""Regressão do banco de avaliação do Chargar sobre o corpus versionado em `tests/dados/avaliacao`."""

from __future__ import annotations

from pathlib import Path

import pytest

from scripts.avaliar_chargar import (
    avaliar_roteamento,
    carregar_roteamento,
    violacoes,
)

CORPUS = Path(__file__).parent / "dados" / "avaliacao"


@pytest.fixture(scope="module")
def roteamento():
    return carregar_roteamento(CORPUS / "roteamento.jsonl")


def test_roteamento_tamanho_e_equilibrio(roteamento) -> None:
    assert len(roteamento) >= 100
    queixa = [c for c in roteamento if c.queixa is not None]
    assert len(queixa) >= 30
    assert sum(not c.queixa for c in queixa) >= sum(bool(c.queixa) for c in queixa)
    assert any(c.foco for c in roteamento) and any(c.foco == () for c in roteamento)


def test_todo_caso_de_roteamento_tem_expectativa(roteamento) -> None:
    com_resultado = {r.caso_id for r in avaliar_roteamento(roteamento)}
    assert {c.id for c in roteamento} == com_resultado


def test_roteamento_sem_regressao(roteamento) -> None:
    assert violacoes(avaliar_roteamento(roteamento)) == []


def test_base_sempre_selecionada(roteamento) -> None:
    caso = next(c for c in roteamento if c.id == "rot-base-oi")
    assert {"notion", "casa"} <= set(caso.grupos_incluem)


# --- respostas: lacuna e alegação de ação ---------------------------------------------------------

from central_ia.agent_chat import _ACTION_CLAIMS  # noqa: E402
from scripts.avaliar_chargar import avaliar_respostas, carregar_respostas  # noqa: E402


@pytest.fixture(scope="module")
def respostas():
    return carregar_respostas(CORPUS / "respostas.jsonl")


def test_respostas_tamanho_e_equilibrio(respostas) -> None:
    lacuna = [c for c in respostas if c.lacuna is not None]
    alegacao = [c for c in respostas if c.avalia_alegacao]
    assert len(lacuna) >= 25 and len(alegacao) >= 40
    assert sum(not c.lacuna for c in lacuna) >= sum(bool(c.lacuna) for c in lacuna)
    assert sum(c.alegacao is None for c in alegacao) >= sum(
        c.alegacao is not None for c in alegacao
    )


def test_toda_resposta_tem_expectativa(respostas) -> None:
    com_resultado = {r.caso_id for r in avaliar_respostas(respostas)}
    assert {c.id for c in respostas} == com_resultado


def test_alegacao_cobre_cada_tipo(respostas) -> None:
    for tool in {entrada[1] for entrada in _ACTION_CLAIMS}:
        positivos = [c for c in respostas if c.alegacao == tool]
        negativos = [
            c
            for c in respostas
            if c.avalia_alegacao
            and c.alegacao is None
            and set(c.ferramentas_rodadas) & set(tool.split("|"))
        ]
        assert positivos, f"sem caso positivo para {tool}"
        assert negativos, f"sem caso com ferramenta rodada para {tool}"


def test_respostas_sem_regressao(respostas) -> None:
    assert violacoes(avaliar_respostas(respostas)) == []
