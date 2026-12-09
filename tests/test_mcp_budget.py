"""Testes do orçamento mensal de chamadas MCP."""

from datetime import datetime
import json
import logging
from concurrent.futures import ThreadPoolExecutor
from datetime import timezone

import pytest

from central_ia.mcp_budget import BudgetExceeded, MonthlyBudget


def test_charge_conta_e_recusa_no_limite(tmp_path) -> None:
    """Permite até o limite e recusa a chamada seguinte."""
    budget = MonthlyBudget(tmp_path / "budget.json", {"tavily": 2})

    budget.charge("tavily")
    assert budget.remaining("tavily") == 1
    budget.charge("tavily")
    assert budget.remaining("tavily") == 0
    with pytest.raises(BudgetExceeded, match="cota do mês de tavily esgotada"):
        budget.charge("tavily")


def test_mes_novo_zera(tmp_path) -> None:
    """Contagens do mês anterior não reduzem o saldo do mês atual."""
    now = [datetime(2026, 11, 30)]
    budget = MonthlyBudget(tmp_path / "budget.json", {"exa": 3}, clock=lambda: now[0])
    budget.charge("exa")
    now[0] = datetime(2026, 12, 1)

    assert budget.remaining("exa") == 3


def test_relogio_que_volta_nao_zera(tmp_path) -> None:
    """Um relógio que retorna ao mês salvo mantém o uso já contado."""
    now = [datetime(2026, 12, 1, tzinfo=timezone.utc)]
    budget = MonthlyBudget(tmp_path / "budget.json", {"exa": 3}, clock=lambda: now[0])
    budget.charge("exa")
    now[0] = datetime(2026, 11, 30, tzinfo=timezone.utc)

    assert budget.remaining("exa") == 2
    budget.charge("exa")
    state = json.loads((tmp_path / "budget.json").read_text(encoding="utf-8"))
    assert state["month"] == "2026-12"
    assert state["counts"] == {"exa": 2}


def test_mes_usa_utc(tmp_path) -> None:
    """A virada do mês é calculada em UTC, mesmo com relógio em outro fuso."""
    now = datetime.fromisoformat("2026-12-01T00:30:00+02:00")
    budget = MonthlyBudget(tmp_path / "budget.json", {"exa": 3}, clock=lambda: now)

    budget.charge("exa")
    state = json.loads((tmp_path / "budget.json").read_text(encoding="utf-8"))
    assert state["month"] == "2026-11"


def test_aviso_80_por_cento_uma_vez(tmp_path, caplog) -> None:
    """Emite um aviso ao alcançar 80% e não repete após recarregar."""
    budget = MonthlyBudget(tmp_path / "budget.json", {"context7": 10})
    with caplog.at_level(logging.WARNING):
        for _ in range(8):
            budget.charge("context7")

    warnings = [record for record in caplog.records if "80%" in record.message]
    assert len(warnings) == 1
    caplog.clear()
    with caplog.at_level(logging.WARNING):
        MonthlyBudget(tmp_path / "budget.json", {"context7": 10}).charge("context7")
    assert not [record for record in caplog.records if "80%" in record.message]


def test_arquivo_corrompido_nao_libera_gasto(tmp_path) -> None:
    """JSON corrompido falha fechado, sem substituir os dados existentes."""
    path = tmp_path / "budget.json"
    path.write_text("{invalido", encoding="utf-8")
    budget = MonthlyBudget(path, {"zapier": 40})

    with pytest.raises(BudgetExceeded, match="^orçamento indisponível$"):
        budget.charge("zapier")
    assert path.read_text(encoding="utf-8") == "{invalido"


def test_limites_padrao() -> None:
    """Os provedores usam as cotas mensais padrão com margem de segurança."""
    from central_ia.mcp_budget import DEFAULT_LIMITS

    assert DEFAULT_LIMITS == {
        "tavily": 1400,
        "firecrawl": 900,
        "context7": 900,
        "exa": 500,
        "zapier": 900,
        "brave": 200,
        "segunda_opiniao": 30,
    }


def test_arquivo_persiste_contagem_e_aviso(tmp_path) -> None:
    """As contagens e o aviso são representados em JSON por mês."""
    path = tmp_path / "budget.json"
    budget = MonthlyBudget(path, {"firecrawl": 5}, clock=lambda: datetime(2026, 11, 3))
    for _ in range(4):
        budget.charge("firecrawl")

    state = json.loads(path.read_text(encoding="utf-8"))
    assert state["month"] == "2026-11"
    assert state["counts"] == {"firecrawl": 4}
    assert state["warned"] == ["firecrawl"]


def test_charge_concorrente_nao_perde_contagens(tmp_path) -> None:
    """Oito threads cobram 800 vezes sem exceções nem atualizações perdidas."""
    budget = MonthlyBudget(tmp_path / "budget.json", {"tavily": 10_000})

    def charge_many(_: int) -> None:
        for _ in range(100):
            budget.charge("tavily")

    with ThreadPoolExecutor(max_workers=8) as workers:
        list(workers.map(charge_many, range(8)))

    assert budget.remaining("tavily") == 9_200
    state = json.loads((tmp_path / "budget.json").read_text(encoding="utf-8"))
    assert state["counts"] == {"tavily": 800}


def test_callback_80_por_cento_uma_vez_e_falha_nao_interrompe(tmp_path, caplog) -> None:
    """O callback é executado uma vez na virada e sua falha não bloqueia cobranças."""
    calls: list[tuple[str, int, int]] = []

    def warn(server: str, used: int, limit: int) -> None:
        calls.append((server, used, limit))
        raise RuntimeError("callback indisponível")

    budget = MonthlyBudget(tmp_path / "budget.json", {"exa": 5}, on_warn=warn)
    with caplog.at_level(logging.WARNING):
        for _ in range(5):
            budget.charge("exa")

    assert calls == [("exa", 4, 5)]
    assert budget.remaining("exa") == 0
    assert any("80%" in record.message for record in caplog.records)


def _brave_headroom(tmp_path):
    """Catálogo com Brave (nuvem pública), Headroom (local) e uma fonte privada local."""
    from central_ia.code_mode import ServerCatalog
    from central_ia.mcp_budget import DEFAULT_LIMITS
    from central_ia.mcp_client import McpServer
    from tests.test_mcp_cloud import _BUSCA, _KEY, _LEITURA, _PerServer

    busca = {**_BUSCA, "name": "brave_web_search"}
    servers = [
        McpServer("casa", "https://casa.local/mcp", "Casa", _KEY),
        McpServer("brave", "https://brave.local/mcp", "Busca", _KEY, cloud=True),
        McpServer("headroom", "https://headroom.local/mcp", "Compressão", _KEY),
    ]
    transport = _PerServer(
        {"casa.local": [_LEITURA], "brave.local": [busca], "headroom.local": [_LEITURA]}
    )
    budget = MonthlyBudget(tmp_path / "budget.json", DEFAULT_LIMITS)
    return ServerCatalog(servers, transport=transport, budget=budget), transport, budget


def test_brave_aparece_no_inventario_com_cota(tmp_path) -> None:
    """O /ferramentas mostra o Brave com a cota de 200 e o Headroom local sem cota."""
    from central_ia.code_mode import HybridTools

    catalog, _, _ = _brave_headroom(tmp_path)

    result = HybridTools(catalog).describe_available()

    assert "**BRAVE** ☁ nuvem · cota 0/200" in result
    assert "**HEADROOM**" in result
    assert "indisponível" not in result


def test_brave_e_cobrado_e_recusado_apos_leitura_privada(tmp_path) -> None:
    """Nuvem pública recusa depois de leitura privada e a chamada recusada não gasta cota."""
    from central_ia.code_mode import _answer_call, _RunState

    catalog, transport, budget = _brave_headroom(tmp_path)
    state = _RunState()

    def call(server, tool):
        return _answer_call({"server": server, "tool": tool, "arguments": {}}, catalog, state)

    assert call("brave", "brave_web_search")["ok"] is True
    assert budget.remaining("brave") == 199
    assert call("casa", "ler")["ok"] is True
    reply = call("brave", "brave_web_search")

    assert reply["ok"] is False
    assert "nuvem bloqueada" in reply["error"]
    assert budget.remaining("brave") == 199


def test_headroom_local_funciona_sem_limite(tmp_path) -> None:
    """Servidor local não é cobrado, então não precisa de entrada em DEFAULT_LIMITS."""
    from central_ia.code_mode import _answer_call, _RunState

    catalog, _, budget = _brave_headroom(tmp_path)

    reply = _answer_call(
        {"server": "headroom", "tool": "ler", "arguments": {}}, catalog, _RunState()
    )

    assert reply["ok"] is True
    with pytest.raises(ValueError, match="sem limite"):
        budget.limit("headroom")


def test_brave_so_expoe_busca_web(tmp_path) -> None:
    """Menor superfície e custo: só `brave_web_search` é anunciada e chamável no Brave."""
    from central_ia.code_mode import HybridTools, ServerCatalog, _answer_call, _RunState
    from central_ia.mcp_budget import DEFAULT_LIMITS
    from central_ia.mcp_client import McpServer
    from tests.test_mcp_cloud import _BUSCA, _KEY, _PerServer

    tools = [{**_BUSCA, "name": name} for name in ("brave_web_search", "brave_local_search")]
    server = McpServer("brave", "https://brave.local/mcp", "Busca", _KEY, cloud=True)
    transport = _PerServer({"brave.local": tools})
    budget = MonthlyBudget(tmp_path / "budget.json", DEFAULT_LIMITS)
    catalog = ServerCatalog([server], transport=transport, budget=budget)

    listed = HybridTools(catalog).describe_available()
    refused = _answer_call(
        {"server": "brave", "tool": "brave_local_search", "arguments": {}}, catalog, _RunState()
    )

    assert "brave_web_search" in listed
    assert "brave_local_search" not in listed
    assert refused["ok"] is False
    assert budget.remaining("brave") == 200
