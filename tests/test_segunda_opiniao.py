"""Testes da ferramenta local `segunda_opiniao`."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest

from central_ia.segunda_opiniao import (
    BUDGET_KEY,
    DAILY_LIMIT,
    TOOL_NAME,
    SegundaOpiniao,
    load_segunda_opiniao,
)
from central_ia.mcp_budget import BudgetExceeded, MonthlyBudget
from central_ia.agent_chat import ChatError
from central_ia.code_mode import (
    PRIVACY_GUARDED_TOOLS,
    CallRefused,
    _RunState,
    _call_local,
)


# ---------------------------------------------------------------------------
# Fixtures helpers
# ---------------------------------------------------------------------------


def _make_budget(tmp_path: Path, limit: int = DAILY_LIMIT) -> MonthlyBudget:
    return MonthlyBudget(tmp_path / "budget.json", {BUDGET_KEY: limit})


class _FakeClient:
    """Dublê do ChatClient: devolve texto ou levanta ChatError."""

    def __init__(self, text: str = "resposta nuvem", error: ChatError | None = None) -> None:
        self.calls: list[list[Any]] = []
        self._text = text
        self._error = error

    def complete(self, messages: list[dict[str, Any]]) -> str:
        self.calls.append(messages)
        if self._error:
            raise self._error
        return self._text


def _tool(
    tmp_path: Path,
    text: str = "resposta nuvem",
    error: ChatError | None = None,
    limit: int = DAILY_LIMIT,
) -> tuple[SegundaOpiniao, _FakeClient, MonthlyBudget]:
    budget = _make_budget(tmp_path, limit)
    client = _FakeClient(text, error)
    tool = SegundaOpiniao(client, budget)
    return tool, client, budget


# ---------------------------------------------------------------------------
# Testes: funcionamento básico
# ---------------------------------------------------------------------------


def test_ask_ok(tmp_path: Path) -> None:
    tool, client, _ = _tool(tmp_path)
    result = tool.ask({"pedido": "quanto é 2+2?"})
    assert "resposta nuvem" in result
    assert "[nuvem" in result
    assert len(client.calls) == 1
    # mensagem do usuário deve chegar ao modelo
    assert client.calls == [[{"role": "user", "content": "quanto é 2+2?"}]]


def test_ask_pedido_vazio(tmp_path: Path) -> None:
    tool, client, _ = _tool(tmp_path)
    result = tool.ask({"pedido": "   "})
    assert "vazio" in result.lower()
    assert client.calls == []


def test_ask_pedido_grande_demais(tmp_path: Path) -> None:
    tool, client, _ = _tool(tmp_path)
    result = tool.ask({"pedido": "x" * 2001})
    assert "2000" in result
    assert client.calls == []


def test_ask_pedido_ausente(tmp_path: Path) -> None:
    tool, client, _ = _tool(tmp_path)
    result = tool.ask({})
    assert "vazio" in result.lower()


# ---------------------------------------------------------------------------
# Testes: limite diário
# ---------------------------------------------------------------------------


def test_limite_diario_esgota(tmp_path: Path) -> None:
    tool, client, budget = _tool(tmp_path, limit=2)
    tool.ask({"pedido": "pergunta 1"})
    tool.ask({"pedido": "pergunta 2"})
    result = tool.ask({"pedido": "pergunta 3"})
    assert "Limite" in result
    assert len(client.calls) == 2  # 3ª não chamou o modelo


def test_limite_diario_exato_30(tmp_path: Path) -> None:
    tool, client, _ = _tool(tmp_path)
    for i in range(DAILY_LIMIT):
        r = tool.ask({"pedido": f"p{i}"})
        assert "[nuvem" in r
    r = tool.ask({"pedido": "uma a mais"})
    assert "Limite" in r


def test_limite_diario_reinicia_no_dia_seguinte(tmp_path: Path) -> None:
    clock = [datetime(2026, 11, 10, tzinfo=timezone.utc)]
    budget = MonthlyBudget(tmp_path / "budget.json", {BUDGET_KEY: 1}, clock=lambda: clock[0])
    budget.charge_daily(BUDGET_KEY)
    with pytest.raises(BudgetExceeded):
        budget.charge_daily(BUDGET_KEY)
    clock[0] += timedelta(days=1)
    budget.charge_daily(BUDGET_KEY)


# ---------------------------------------------------------------------------
# Testes: filtro de CPF/CNPJ
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "texto",
    ["cpf: 123.456.789-09", "cnpj: 12.345.678/0001-90"],
)
def test_filtro_cpf_cnpj(tmp_path: Path, texto: str) -> None:
    tool, client, _ = _tool(tmp_path)
    result = tool.ask({"pedido": texto})
    assert "recusado" in result.lower()
    assert client.calls == []


# ---------------------------------------------------------------------------
# Testes: falha do modelo de nuvem
# ---------------------------------------------------------------------------


def test_falha_nuvem_vira_mensagem_curta(tmp_path: Path) -> None:
    tool, _, _ = _tool(tmp_path, error=ChatError("timeout"))
    result = tool.ask({"pedido": "pergunta"})
    assert "nuvem" in result.lower()
    assert len(result) < 160


# ---------------------------------------------------------------------------
# Testes: PRIVACY_GUARDED_TOOLS e _call_local
# ---------------------------------------------------------------------------


def test_segunda_opiniao_esta_em_privacy_guarded_tools() -> None:
    assert TOOL_NAME in PRIVACY_GUARDED_TOOLS


def test_call_local_recusa_depois_de_leitura_privada(tmp_path: Path) -> None:
    tool, _, _ = _tool(tmp_path)
    local = tool.local_tools()
    state = _RunState()
    state.read_private = True
    with pytest.raises(CallRefused):
        _call_local(TOOL_NAME, {"pedido": "x"}, state, local)


def test_call_local_ok_sem_leitura_privada(tmp_path: Path) -> None:
    tool, client, _ = _tool(tmp_path)
    local = tool.local_tools()
    state = _RunState()
    result = _call_local(TOOL_NAME, {"pedido": "quanto é 2+2?"}, state, local)
    assert "[nuvem" in result
    assert len(client.calls) == 1


def test_local_tools_registra_ferramenta(tmp_path: Path) -> None:
    tool, _, _ = _tool(tmp_path)
    tools = tool.local_tools()
    assert TOOL_NAME in tools
    desc, schema, fn = tools[TOOL_NAME]
    assert "nuvem" in desc.lower()
    assert "pedido" in schema["properties"]
    assert callable(fn)


# ---------------------------------------------------------------------------
# Testes: load_segunda_opiniao
# ---------------------------------------------------------------------------


def test_load_sem_omniroute_url(tmp_path: Path) -> None:
    budget = _make_budget(tmp_path)
    result = load_segunda_opiniao({}, budget)
    assert result is None


def test_load_com_config_valida(tmp_path: Path) -> None:
    key_file = tmp_path / "key.txt"
    key_file.write_text("a" * 32)
    budget = _make_budget(tmp_path)
    env = {
        "OMNIROUTE_URL": "http://localhost:8080",
        "OMNIROUTE_KEY_FILE": str(key_file),
    }
    result = load_segunda_opiniao(env, budget)
    assert isinstance(result, SegundaOpiniao)
