"""Testes das ferramentas de rotina do Chargar (criar/apagar pelo cartão, listar sem cartão)."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

import pytest

from central_ia.code_mode import _GROUP_KEYWORDS, _LOCAL_GROUPS, _TOOL_GROUPS
from central_ia.rotina_tools import RotinaTools
from central_ia.rotinas import load_routines
from central_ia.write_gate import is_write_tool

NOW = datetime(2026, 12, 5, 6, 0)


@pytest.fixture
def tools(tmp_path: Path) -> RotinaTools:
    return RotinaTools(tmp_path / "rotinas.json", clock=lambda: NOW)


def test_criar_grava_e_listar_mostra(tools: RotinaTools, tmp_path: Path) -> None:
    answer = tools.criar(
        {"nome": "manha", "hora": "07:30", "pedido": "Resuma minha agenda", "dias": ["seg", "qua"]}
    )
    assert answer.startswith("Rotina manha gravada")
    assert load_routines(tmp_path / "rotinas.json")[0].days == (0, 2)
    assert "manha: 07:30 (seg, qua): Resuma minha agenda" in tools.listar({})


def test_criar_sem_dias_vale_todo_dia(tools: RotinaTools) -> None:
    tools.criar({"nome": "m", "hora": "07:30", "pedido": "Oi"})
    assert "todo dia" in tools.listar({})


@pytest.mark.parametrize(
    "arguments",
    [
        {"nome": "m", "hora": "7h", "pedido": "Oi"},
        {"nome": "", "hora": "07:30", "pedido": "Oi"},
        {"nome": "m", "hora": "07:30", "pedido": " "},
        {"nome": "m", "hora": "07:30", "pedido": "Oi", "dias": ["segunda"]},
        {"nome": "m", "hora": "07:30", "pedido": "Oi", "dias": "seg"},
        {"nome": "m", "hora": "07:30", "pedido": "x" * 601},
    ],
)
def test_criar_recusa_entrada_invalida(tools: RotinaTools, tmp_path: Path, arguments: dict) -> None:
    assert tools.criar(arguments).startswith("Não gravei a rotina")
    assert not (tmp_path / "rotinas.json").exists()


def test_apagar(tools: RotinaTools) -> None:
    tools.criar({"nome": "m", "hora": "07:30", "pedido": "Oi"})
    assert tools.apagar({"nome": "m"}) == "Rotina m apagada."
    assert tools.apagar({"nome": "m"}) == "Não existe rotina chamada m."
    assert tools.listar({}) == "Nenhuma rotina gravada."


def test_listar_com_arquivo_corrompido_nao_levanta(tools: RotinaTools, tmp_path: Path) -> None:
    (tmp_path / "rotinas.json").write_text(json.dumps({"a": 1}), encoding="utf-8")
    assert tools.listar({}).startswith("Não consegui ler")


def test_criar_e_apagar_passam_pelo_cartao_listar_nao() -> None:
    assert is_write_tool("rotina_criar") and is_write_tool("rotina_apagar")
    assert not is_write_tool("rotina_listar")


def test_ferramentas_estao_no_grupo_rotinas(tools: RotinaTools) -> None:
    names = set(tools.local_tools())
    assert names == {n for n, g in _LOCAL_GROUPS.items() if g == "rotinas"}
    assert "rotinas" in _TOOL_GROUPS


@pytest.mark.parametrize(
    "phrase",
    [
        "todo dia às 7h me resume a agenda",
        "toda segunda me lembra de pagar o aluguel",
        "cria uma rotina pra mim",
        "me avisa diariamente do clima",
        "de segunda a sexta às 8h manda o resumo",
        "quais são minhas rotinas?",
        "apaga a rotina da manhã",
    ],
)
def test_frase_ativa_o_grupo_rotinas(phrase: str) -> None:
    import re
    import unicodedata

    text = unicodedata.normalize("NFKD", phrase.casefold()).encode("ascii", "ignore").decode()
    assert re.search(_GROUP_KEYWORDS["rotinas"], text)


@pytest.mark.parametrize("phrase", ["liga a lâmpada", "o que tem na agenda hoje?", "bom dia"])
def test_frase_comum_nao_ativa_o_grupo_rotinas(phrase: str) -> None:
    import re

    assert not re.search(_GROUP_KEYWORDS["rotinas"], phrase.casefold())
