"""Task 8: guarda de nuvem, Zapier por lista de permitidas, orçamento ligado e `pensar`."""

from unittest.mock import Mock

import pytest

from central_ia.code_mode import (
    ALLOWED_TOOLS,
    ALLOWED_TOOLS_HOSTS,
    CallRefused,
    HybridTools,
    ServerCatalog,
    _answer_call,
    _check_private,
    _RunState,
)
from central_ia.mcp_budget import DEFAULT_LIMITS, BudgetWarning, MonthlyBudget
from central_ia.mcp_client import McpServer
from central_ia.write_gate import WriteGate, is_write_tool
from tests.test_mcp_code_mode import FakeMcpTransport

_KEY = "token-sintetico-0123456789abcdef0123"
_BUSCA = {
    "name": "tavily_search",
    "description": "Busca na web",
    "inputSchema": {"type": "object", "properties": {"q": {"type": "string"}}},
}
_LEITURA = {
    "name": "ler",
    "description": "Lê dado privado",
    "inputSchema": {"type": "object", "properties": {}},
}
_ZAPIER_PERMITIDAS = (
    "execute_zapier_read_action",
    "execute_zapier_write_action",
    "inspect_zapier_actions",
    "list_zapier_connections",
)
_ZAPIER_NEGADAS = (
    "enable_zapier_action",
    "disable_zapier_action",
    "create_zapier_skill",
    "update_zapier_skill",
    "delete_zapier_skill",
    "write_code_action",
    "manage_zapier_connections",
    "auto_provision_mcp",
    "get_configuration_url",
    "send_feedback",
)


class _PerServer(FakeMcpTransport):
    """Cada URL anuncia as suas ferramentas; `tools/call` devolve `feito:<nome>`."""

    def __init__(self, by_host):
        super().__init__()
        self.by_host = by_host

    def __call__(self, url, headers, body, timeout):
        self.tools = self.by_host[url.split("//")[1].split("/")[0]]
        return super().__call__(url, headers, body, timeout)


def _calls(transport):
    """Chamadas de ferramenta feitas; o inspect de validação do Zapier é grátis e fica de fora."""
    names = [r["params"]["name"] for _, _, r in transport.requests if r["method"] == "tools/call"]
    return [n for n in names if n != "inspect_zapier_actions"]


def _zapier_tool(name):
    props = {
        "selected_api": {"type": "string"},
        "action": {"type": "string"},
        "tool_name": {"type": "string"},
        "params": {"type": "object"},
    }
    return {
        "name": name,
        "description": name,
        "inputSchema": {"type": "object", "properties": props},
    }


def _catalog(tmp_path, **extra):
    servers = [
        McpServer("casa", "https://casa.local/mcp", "Casa", _KEY),
        McpServer("tavily", "https://tavily.local/mcp", "Web", _KEY, cloud=True),
        McpServer("zapier", "https://mcp.zapier.com/api/v1/connect", "Zapier", _KEY, cloud=True),
    ]
    transport = _PerServer(
        {
            "casa.local": [_LEITURA],
            "tavily.local": [_BUSCA],
            "mcp.zapier.com": [_zapier_tool(n) for n in (*_ZAPIER_PERMITIDAS, *_ZAPIER_NEGADAS)],
        }
    )
    budget = MonthlyBudget(tmp_path / "budget.json", DEFAULT_LIMITS, **extra)
    return ServerCatalog(servers, transport=transport, budget=budget), transport, budget


def _call(catalog, state, server, tool, arguments=None):
    message = {"server": server, "tool": tool, "arguments": arguments or {}}
    return _answer_call(message, catalog, state)


def test_nuvem_recusada_depois_de_ler_privado(tmp_path):
    catalog, transport, _ = _catalog(tmp_path)
    state = _RunState()

    assert _call(catalog, state, "casa", "ler")["ok"] is True
    reply = _call(catalog, state, "tavily", "tavily_search", {"q": "x"})

    assert reply["ok"] is False
    assert "nuvem bloqueada" in reply["error"]
    assert "tavily_search" not in _calls(transport)


def test_ler_web_depois_notion_ok(tmp_path):
    catalog, _, _ = _catalog(tmp_path)
    state = _RunState()

    assert _call(catalog, state, "tavily", "tavily_search", {"q": "x"})["ok"] is True
    assert _call(catalog, state, "casa", "ler")["ok"] is True


def test_nuvem_libera_na_proxima_mensagem_do_dono(tmp_path):
    catalog, _, _ = _catalog(tmp_path)
    tools = HybridTools(catalog)
    tools.run("ler", "{}")
    assert tools.run("tavily_search", "{}").startswith("Erro: ")

    tools.begin_message()

    assert tools.run("tavily_search", "{}") == "feito:tavily_search"


def test_leitura_direta_de_servidor_nao_cloud_tambem_bloqueia(tmp_path):
    catalog, _, _ = _catalog(tmp_path)
    tools = HybridTools(catalog)

    tools.run("ler", "{}")

    assert "nuvem bloqueada" in tools.run("tavily_search", "{}")


def test_zapier_so_anuncia_a_lista_permitida(tmp_path):
    catalog, _, _ = _catalog(tmp_path)

    text = catalog.describe("zapier")

    for name in _ZAPIER_PERMITIDAS:
        assert name in text
    for name in _ZAPIER_NEGADAS:
        assert name not in text


@pytest.mark.parametrize("tool", _ZAPIER_NEGADAS)
def test_zapier_lista_permitida(tmp_path, tool):
    catalog, transport, _ = _catalog(tmp_path)

    with pytest.raises(CallRefused):
        catalog.call("zapier", tool, {})

    assert _calls(transport) == []


def test_zapier_read_livre_e_so_a_execucao_e_cobrada(tmp_path):
    catalog, transport, budget = _catalog(tmp_path)

    for name in ("execute_zapier_read_action", "inspect_zapier_actions", "list_zapier_connections"):
        assert catalog.call("zapier", name, {}) == f"feito:{name}"

    assert budget.remaining("zapier") == DEFAULT_LIMITS["zapier"] - 1


def test_zapier_write_exige_confirmo(tmp_path):
    catalog, transport, budget = _catalog(tmp_path)
    notify = Mock(return_value=12)
    gate = WriteGate()
    gate.bind(notify)
    catalog._write_gate = gate
    args = {"selected_api": "gmail", "action": "enviar"}

    answer = catalog.call("zapier", "execute_zapier_write_action", args)
    args["action"] = "alterado depois"

    assert "Nada foi gravado" in answer
    assert "gmail" in notify.call_args.args[0]
    assert _calls(transport) == []
    assert budget.remaining("zapier") == DEFAULT_LIMITS["zapier"]  # pedido não gasta cota

    assert "Gravado" in gate.handle_decision(12, True)

    sent = [r for _, _, r in transport.requests if r["method"] == "tools/call"]
    assert sent[0]["params"]["arguments"] == {"selected_api": "gmail", "action": "enviar"}
    assert budget.remaining("zapier") == DEFAULT_LIMITS["zapier"] - 1


def test_zapier_write_sem_gate_e_recusada(tmp_path):
    catalog, transport, _ = _catalog(tmp_path)

    with pytest.raises(CallRefused, match="escrita desativada"):
        catalog.call("zapier", "execute_zapier_write_action", {})

    assert _calls(transport) == []


def test_write_gate_reconhece_zapier_write():
    assert is_write_tool("execute_zapier_write_action")
    assert not is_write_tool("execute_zapier_read_action")


def test_cota_esgotada_vira_recusa_sem_chamar_o_servidor(tmp_path):
    catalog, transport, _ = _catalog(tmp_path)
    catalog._budget = MonthlyBudget(tmp_path / "pequeno.json", {"tavily": 1})

    catalog.call("tavily", "tavily_search", {})
    with pytest.raises(CallRefused, match="cota do mês de tavily esgotada"):
        catalog.call("tavily", "tavily_search", {})

    assert _calls(transport) == ["tavily_search"]


def test_servidor_nao_cloud_nao_gasta_cota(tmp_path):
    catalog, _, budget = _catalog(tmp_path)

    catalog.call("casa", "ler", {})

    assert not (tmp_path / "budget.json").exists()
    assert budget.remaining("tavily") == DEFAULT_LIMITS["tavily"]


def test_nuvem_sem_orcamento_falha_fechado(tmp_path):
    catalog, transport, _ = _catalog(tmp_path)
    catalog._budget = None

    with pytest.raises(CallRefused, match="orçamento"):
        catalog.call("tavily", "tavily_search", {})

    assert _calls(transport) == []


def test_aviso_de_80_por_cento_uma_vez_ao_operador(tmp_path):
    warn = BudgetWarning()
    notify = Mock(return_value=12)
    warn.bind(notify)
    catalog, _, _ = _catalog(tmp_path, on_warn=warn)
    catalog._budget = MonthlyBudget(tmp_path / "b.json", {"tavily": 5, "zapier": 40}, on_warn=warn)

    for _ in range(5):
        catalog.call("tavily", "tavily_search", {})

    notify.assert_called_once()
    text = notify.call_args.args[0]
    assert "tavily" in text and "80%" in text and _KEY not in text


def test_aviso_sem_bind_nao_levanta():
    BudgetWarning()("tavily", 4, 5)


def test_zapier_le_e_depois_nuvem_publica_e_delegar_recusados(tmp_path):
    catalog, transport, _ = _catalog(tmp_path)
    state = _RunState()

    assert _call(catalog, state, "zapier", "inspect_zapier_actions")["ok"] is True
    reply = _call(catalog, state, "tavily", "tavily_search", {"q": "texto lido"})

    assert reply["ok"] is False and "nuvem bloqueada" in reply["error"]
    assert "tavily_search" not in _calls(transport)
    with pytest.raises(CallRefused, match="delegar bloqueada"):
        _check_private("delegar", state)
    # o próprio Zapier continua acessível (escrita passa pelo CONFIRMO)
    assert _call(catalog, state, "zapier", "execute_zapier_read_action")["ok"] is True


def test_zapier_marca_leitura_antes_da_chamada_mesmo_se_falhar(tmp_path):
    catalog, _, _ = _catalog(tmp_path)
    state = _RunState()

    _call(catalog, state, "zapier", "enable_zapier_action")  # recusada, mas já conta

    assert state.read_private is True


def test_zapier_libera_na_proxima_mensagem(tmp_path):
    catalog, _, _ = _catalog(tmp_path)
    tools = HybridTools(catalog)
    tools.run("execute_zapier_read_action", "{}")
    assert tools.run("tavily_search", "{}").startswith("Erro: ")

    tools.begin_message()

    assert tools.run("tavily_search", "{}") == "feito:tavily_search"


def test_tavily_nao_marca_leitura_privada(tmp_path):
    catalog, _, _ = _catalog(tmp_path)
    state = _RunState()

    _call(catalog, state, "tavily", "tavily_search")

    assert state.read_private is False


def test_lista_permitida_vale_por_host_mesmo_com_outro_nome(tmp_path):
    zap = McpServer("zap", "https://mcp.zapier.com/api/v1/connect", "Z", _KEY, cloud=True)
    transport = _PerServer({"mcp.zapier.com": [_zapier_tool(n) for n in _ZAPIER_NEGADAS]})
    budget = MonthlyBudget(tmp_path / "b.json", {"zap": 5})
    catalog = ServerCatalog([zap], transport=transport, budget=budget)

    with pytest.raises(CallRefused):
        catalog.call("zap", "enable_zapier_action", {})

    assert _calls(transport) == []
    state = _RunState()
    _call(catalog, state, "zap", "enable_zapier_action")
    assert state.read_private is True  # fonte privada também por host


def test_zapier_so_cobra_cota_ao_executar_acao(tmp_path):
    catalog, _, budget = _catalog(tmp_path)
    state = _RunState()
    before = budget.remaining("zapier")

    _call(catalog, state, "zapier", "inspect_zapier_actions")
    _call(catalog, state, "zapier", "list_zapier_connections")
    assert budget.remaining("zapier") == before

    _call(catalog, state, "zapier", "execute_zapier_read_action")
    assert budget.remaining("zapier") == before - 1


def test_zapier_read_repetida_na_mesma_mensagem_usa_o_resultado_guardado(tmp_path):
    catalog, transport, budget = _catalog(tmp_path)
    state = _RunState()
    before = budget.remaining("zapier")
    args = {"selected_api": "YouTubeV4CLIAPI", "action": "find_video"}

    first = _call(catalog, state, "zapier", "execute_zapier_read_action", args)
    again = _call(catalog, state, "zapier", "execute_zapier_read_action", dict(args))

    assert again["ok"] is True
    assert again["result"] == (
        "Já consultado neste pedido; não repita: responda com isto.\n" + first["result"]
    )
    assert _calls(transport) == ["execute_zapier_read_action"]
    assert budget.remaining("zapier") == before - 1

    other = {**args, "action": "get_report"}
    _call(catalog, state, "zapier", "execute_zapier_read_action", other)
    _call(catalog, _RunState(), "zapier", "execute_zapier_read_action", args)  # outra mensagem
    assert len(_calls(transport)) == 3


_GMAIL_ITEM = {
    "id": "m1",
    "from": "Mercado Livre <no-reply@mercadolivre.com>",
    "subject": "Seu pedido chegou",
    "date": "2026-11-03",
    "message_url": "https://mail.google.com/mail/u/0/#all/m1",
    "body_plain": "x" * 5000,
    "body_html": "<html>" + "y" * 50000,
    "raw": "z" * 50000,
    "labels": ["INBOX"],
    "all_attachments": [{"name": "a", "data": "d" * 5000}],
}


def test_leitura_do_zapier_vem_enxuta_e_com_aviso(tmp_path):
    import json

    from central_ia.code_mode import _slim_read_result

    big = json.dumps({"results": [dict(_GMAIL_ITEM, id=f"m{i}") for i in range(14)]})

    slim = json.loads(_slim_read_result(big))

    assert len(slim["results"]) == 5
    assert slim["aviso"] == "mostrando 5 de 14 resultados"
    first = slim["results"][0]
    assert first["subject"] == "Seu pedido chegou"
    assert first["message_url"].endswith("#all/m1")
    assert len(first["body_plain"]) == 500
    assert first["labels"] == ["INBOX"]  # aninhado pequeno fica
    assert not {"raw", "body_html", "all_attachments"} & set(first)
    assert len(json.dumps(slim)) < 6000


def test_leitura_pequena_ou_fora_do_formato_passa_igual(tmp_path):
    from central_ia.code_mode import _slim_read_result

    assert _slim_read_result("texto simples") == "texto simples"
    assert _slim_read_result('{"outro": 1}') == '{"outro": 1}'
    small = '{"results": [{"title": "t"}]}'
    assert _slim_read_result(small) == small


def test_catalogo_enxuga_a_leitura_do_zapier(tmp_path):
    import json

    catalog, _, _ = _catalog(tmp_path)
    big = json.dumps({"results": [dict(_GMAIL_ITEM, id=f"m{i}") for i in range(14)]})
    catalog._clients["zapier"].call_tool = lambda name, arguments: big
    catalog._clients["zapier"].call_tool_parts = lambda name, arguments: (big, [])

    out = json.loads(catalog.call("zapier", "execute_zapier_read_action", {}))

    assert len(out["results"]) == 5


def _zapier_with_schema(tmp_path, params, *, depends_on=None, fail_inspect=False):
    """Catálogo cujo Zapier responde ao inspect com o esquema dado e registra os execute."""
    import json

    from central_ia.mcp_client import McpError

    catalog, _, budget = _catalog(tmp_path)
    seen = {"inspect": 0, "execute": 0}

    def fake(name, arguments):
        if name == "inspect_zapier_actions":
            seen["inspect"] += 1
            if fail_inspect:
                raise McpError("fora")
            action = {
                "key": arguments["action"],
                "action_type": "search",
                "tool": "execute_zapier_read_action",
                "tool_name": "x_find",
                "params": params,
            }
            if depends_on:
                action["dynamic_properties_depends_on"] = depends_on
            return json.dumps([{"actions": [action]}])
        seen["execute"] += 1
        return "{}"

    catalog._clients["zapier"].call_tool = fake
    catalog._clients["zapier"].call_tool_parts = lambda name, arguments: (fake(name, arguments), [])
    return catalog, budget, seen


_FIND = [{"key": "title", "required": True}, {"key": "drive"}]


def _read(catalog, params):
    args = {"selected_api": "GoogleSheetsV2CLIAPI", "action": "find_spreadsheet", "params": params}
    return catalog.call("zapier", "execute_zapier_read_action", args)


def test_zapier_params_chave_desconhecida_e_recusada_sem_gastar_task(tmp_path):
    catalog, budget, seen = _zapier_with_schema(tmp_path, _FIND)
    before = budget.remaining("zapier")

    with pytest.raises(CallRefused) as caught:
        _read(catalog, {"name": "x", "title": "t"})

    assert "name" in str(caught.value) and "title, drive" in str(caught.value)
    assert seen["execute"] == 0
    assert budget.remaining("zapier") == before


def test_zapier_params_obrigatorio_faltando_e_recusado(tmp_path):
    catalog, _, seen = _zapier_with_schema(tmp_path, _FIND)

    with pytest.raises(CallRefused) as caught:
        _read(catalog, {"drive": "d"})

    assert "title" in str(caught.value)
    assert seen["execute"] == 0


def test_zapier_params_validos_passam_e_o_esquema_e_buscado_uma_vez(tmp_path):
    catalog, _, seen = _zapier_with_schema(tmp_path, _FIND)

    _read(catalog, {"title": "a"})
    catalog_second = _read(catalog, {"title": "b"})

    assert catalog_second == "{}"
    assert seen == {"inspect": 1, "execute": 2}


def test_zapier_params_dinamicos_ou_inspect_fora_nao_bloqueiam(tmp_path):
    catalog, _, seen = _zapier_with_schema(tmp_path, _FIND, depends_on=["template"])
    _read(catalog, {"qualquer": 1})
    assert seen["execute"] == 1

    catalog, _, seen = _zapier_with_schema(tmp_path, _FIND, fail_inspect=True)
    _read(catalog, {"qualquer": 1})
    assert seen["execute"] == 1


def test_allowed_tools_com_write_no_nome_passam_pelo_write_gate():
    tools = {
        t for allowed in (*ALLOWED_TOOLS.values(), *ALLOWED_TOOLS_HOSTS.values()) for t in allowed
    }
    assert tools
    for tool in tools:
        if "write" in tool:
            assert is_write_tool(tool), tool


def test_erro_de_gravacao_do_orcamento_vira_recusa(tmp_path):
    catalog, transport, _ = _catalog(tmp_path)
    catalog._budget = Mock()
    catalog._budget.charge.side_effect = PermissionError("disco")

    with pytest.raises(CallRefused, match="orçamento indisponível"):
        catalog.call("tavily", "tavily_search", {})

    assert _calls(transport) == []
    assert HybridTools(catalog).run("tavily_search", "{}") == "Erro: orçamento indisponível"


_PUBLICAS_PERMITIDAS = {
    "tavily": ("https://mcp.tavily.com/mcp/", ("tavily_search", "tavily_extract")),
    "exa": ("https://mcp.exa.ai/mcp", ("web_search_exa", "web_fetch_exa")),
    "firecrawl": ("https://mcp.firecrawl.dev/v2/mcp", ("firecrawl_scrape", "firecrawl_search")),
    "context7": ("https://mcp.context7.com/mcp", ("resolve-library-id", "query-docs")),
}
_PUBLICAS_NEGADAS = (
    "tavily_crawl",
    "tavily_research",
    "agent_run",
    "firecrawl_agent",
    "firecrawl_crawl",
    "firecrawl_monitor_create",
    "firecrawl_interact",
)


@pytest.mark.parametrize("name", sorted(_PUBLICAS_PERMITIDAS))
def test_busca_publica_so_anuncia_a_lista_permitida(tmp_path, name):
    url, allowed = _PUBLICAS_PERMITIDAS[name]
    host = url.split("//")[1].split("/")[0]
    tools = [
        {"name": n, "description": n, "inputSchema": {"type": "object", "properties": {}}}
        for n in (*allowed, *_PUBLICAS_NEGADAS)
    ]
    catalog = ServerCatalog(
        [McpServer(name, url, "Web", _KEY, cloud=True)],
        transport=_PerServer({host: tools}),
        budget=MonthlyBudget(tmp_path / "b.json", {name: 50}),
    )

    text = catalog.describe(name)

    for tool in allowed:
        assert tool in text
    for tool in _PUBLICAS_NEGADAS:
        assert tool not in text
    with pytest.raises(CallRefused):
        catalog.call(name, "firecrawl_crawl", {})
    assert not catalog.is_private_source(name)  # a lista não faz da busca pública uma fonte privada
