"""Inventário do dono: cache real, cotas, falhas e metadados sem credenciais."""

from pathlib import Path
from unittest.mock import Mock

from central_ia.code_mode import HybridTools, ServerCatalog
from central_ia.mcp_budget import MonthlyBudget
from central_ia.mcp_client import McpServer
from tests.test_mcp_code_mode import FakeMcpTransport


def test_inventory_groups_filters_marks_and_reads_actual_budget(tmp_path: Path) -> None:
    """Lista só permitidas, com descrições curtas, escrita e limite configurado."""
    transport = FakeMcpTransport(
        tools=[
            {"name": "execute_zapier_write_action", "description": "Grava " + "x " * 80},
            {"name": "proibida", "description": "Não anunciar"},
        ]
    )
    budget = MonthlyBudget(tmp_path / "budget.json", {"zapier": 7})
    budget.charge("zapier")
    catalog = ServerCatalog(
        [McpServer("zapier", "https://example.invalid/mcp", "", "synthetic", cloud=True)],
        transport=transport,
        budget=budget,
    )
    catalog.describe("")
    transport.requests.clear()
    local_call = Mock()
    tools = HybridTools(catalog, local_tools={"pensar": ("Organiza passos", {}, local_call)})

    result = tools.describe_available()

    assert "**ZAPIER** ☁ nuvem · cota 1/7" in result
    assert "`execute_zapier_write_action` ✎" in result
    assert "Ações em apps conectados" in result  # descrição fixa do servidor conhecido
    assert "proibida" not in result
    assert "Grava" not in result  # só os nomes, sem a descrição de cada ferramenta
    assert "**LOCAL**\nFunções do Chargar" in result
    assert "`pensar`" in result
    assert result.endswith(
        "✎ = grava algo; aprove no cartão pelo botão ou reação 👍; recuse com 👎."
    )
    assert "CONFIRMO ESCRITA" not in result
    assert transport.requests == []
    assert budget.remaining("zapier") == 6
    local_call.assert_not_called()


def test_inventory_queries_cold_or_expired_cache_but_not_recent_failures() -> None:
    """Cache frio ou vencido consulta o servidor; falha recente não gera nova tentativa."""
    now = [0.0]
    transport = FakeMcpTransport(tools=[{"name": "agora", "description": "Hora"}])
    catalog = ServerCatalog(
        [McpServer("casa", "https://example.invalid/mcp", "", "synthetic")],
        transport=transport,
        clock=lambda: now[0],
    )
    assert "`agora`" in catalog.describe_available()  # cache frio: consulta
    assert transport.requests
    transport.requests.clear()
    assert "`agora`" in catalog.describe_available()  # cache válido: sem rede
    assert not transport.requests
    catalog._failed_at["casa"] = now[0]
    assert "indisponível" in catalog.describe_available()  # falha recente: sem nova tentativa
    assert not transport.requests
    now[0] = 301.0  # falha e cache vencidos: consulta de novo
    assert "`agora`" in catalog.describe_available()
    assert transport.requests


def test_inventory_redacts_remote_metadata_and_budget_errors(tmp_path: Path) -> None:
    """Nem token conhecido, URL, credencial ou erro de disco entra na resposta."""
    token = "synthetic-" + "x" * 32
    transport = FakeMcpTransport(
        tools=[
            {"name": "agora", "description": f"{token}\nhttps://example.invalid/?key=hidden"},
            {"name": "ler", "description": "token=hidden bearer hidden password=hidden"},
        ]
    )
    budget = MonthlyBudget(tmp_path / "budget.json", {"outro": 2})
    catalog = ServerCatalog(
        [
            McpServer(
                "casa",
                "https://example.invalid/mcp",
                f"{token} https://example.invalid/?key=hidden",
                token,
                cloud=True,
            )
        ],
        transport=transport,
        budget=budget,
    )
    catalog.describe("")

    result = catalog.describe_available()

    for private in (token, "https://", "hidden", "example.invalid"):
        assert private not in result
    assert "cota indisponível" in result


def test_inventory_keeps_healthy_server_when_another_is_unavailable() -> None:
    """Um servidor sem descoberta não elimina as ferramentas dos demais."""
    transport = FakeMcpTransport(tools=[{"name": "agora", "description": "Hora"}])
    catalog = ServerCatalog(
        [McpServer(name, "https://example.invalid/mcp", "", "synthetic") for name in ("pc", "e2")],
        transport=transport,
    )
    catalog._tools("e2")
    catalog._failed_at["pc"] = catalog._clock()

    result = catalog.describe_available()

    assert "**PC**\nindisponível agora" in result
    assert "**E2**" in result and "`agora`" in result


def test_server_description_is_first_sentence_cut_at_word_boundary() -> None:
    """A descrição do servidor não mostra a frase de cota nem corta palavra no meio."""
    from central_ia.code_mode import _short_about

    assert _short_about("Busca na web (Tavily). Cota grátis de 1500 créditos por mês.") == (
        "Busca na web (Tavily)"
    )
    assert _short_about("Leitura do trabalhador da GRU na e2: estado, logs e memoria.") == (
        "Leitura do trabalhador da GRU na e2: estado, logs e memoria"
    )
    long = "Lê o texto de páginas públicas da web (somente leitura; conteúdo limitado a poucos mil caracteres)"
    cut = _short_about(long)
    assert cut.endswith("…") and len(cut) <= 71 and not cut[:-1].endswith(" ")
    assert long.startswith(cut[:-1])


def test_inventory_strips_markup_from_unknown_server_descriptions() -> None:
    """Descrição vinda da configuração não vira negrito nem código no Telegram."""
    transport = FakeMcpTransport(tools=[{"name": "agora", "description": "Hora"}])
    catalog = ServerCatalog(
        [McpServer("novo", "https://example.invalid/mcp", "Faz *coisas* com `código`", "t")],
        transport=transport,
    )

    result = catalog.describe_available()

    assert "**NOVO**\nFaz coisas com código\n`agora`" in result


def test_inventory_names_google_agenda_in_casa_group() -> None:
    """Identifica o Google Agenda no grupo CASA e preserva as ferramentas anunciadas."""
    transport = FakeMcpTransport(
        tools=[{"name": "agenda_criar_evento"}, {"name": "agenda_proximos"}]
    )
    catalog = ServerCatalog(
        [McpServer("casa", "https://example.invalid/mcp", "", "synthetic")],
        transport=transport,
    )

    result = HybridTools(catalog).describe_available()

    assert "**CASA**" in result
    assert "Google Agenda" in result
    assert "`agenda_criar_evento` ✎" in result
    assert "`agenda_proximos`" in result
