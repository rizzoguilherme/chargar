"""Anúncios leves preservam o catálogo e as guardas; todos os MCPs são dublês."""

import copy
import json
import re
from unittest.mock import Mock, patch

import pytest

from central_ia.agent_chat import Conversation
from central_ia.code_mode import ALLOWED_TOOLS, HybridTools, ServerCatalog
from central_ia.mcp_client import McpServer
from central_ia.write_gate import WriteGate
from tests.test_mcp_cloud import _PerServer, _calls, _catalog
from tests.test_mcp_code_mode import _ScriptedModel


def _spec(name):
    return {
        "name": name,
        "description": "Descrição externa muito extensa. " * 30,
        "inputSchema": {"type": "object", "properties": {}},
    }


@pytest.fixture
def hybrid():
    names = ["notion", "casa", "memoria", "web", "openalex", "e2", "sitio", *ALLOWED_TOOLS]
    specs = {
        name: [_spec(tool) for tool in sorted(ALLOWED_TOOLS.get(name, {name + "_ler"}))]
        for name in dict.fromkeys(names)
    }
    servers = [McpServer(name, f"http://{name}.local/mcp", name, "") for name in specs]
    transport = _PerServer({f"{name}.local": tools for name, tools in specs.items()})
    catalog = ServerCatalog(servers, transport=transport)
    local = {"pensar": ("Organiza passos", {"type": "object"}, lambda arguments: "ok")}
    return HybridTools(catalog, local_tools=local), catalog


def _names(tools):
    return {definition["function"]["name"] for definition in tools.definitions()}


def test_compacta_sem_mudar_esquema_ou_catalogo(hybrid):
    tools, catalog = hybrid
    schema = {
        "type": "object",
        "properties": {
            "description": {"type": "string", "description": "longa " * 100},
            "enum": {"type": "string", "description": "longa " * 100, "enum": ["a", "b"]},
            "items": {
                "type": "array",
                "description": "Curta e útil",
                "items": {"$ref": "#/$defs/description", "description": "longa " * 100},
            },
        },
        "$defs": {"description": {"type": "string", "description": "longa " * 100}},
        "anyOf": [{"required": ["description"]}, {"required": ["enum"]}],
        "required": ["description"],
        "additionalProperties": False,
        "default": {"description": "dado " * 100},
    }
    original = next(tool for server, tool in catalog.tool_specs() if server == "notion")
    original["inputSchema"] = schema
    before = copy.deepcopy(original)
    definitions = tools.definitions()
    advertised = next(
        d["function"] for d in definitions if d["function"]["name"] == original["name"]
    )
    expected = copy.deepcopy(schema)
    del expected["properties"]["description"]["description"]
    del expected["properties"]["enum"]["description"]
    del expected["properties"]["items"]["items"]["description"]
    del expected["$defs"]["description"]["description"]
    assert advertised["parameters"] == expected
    assert len(advertised["description"]) <= 150
    assert original == before
    assert json.loads(json.dumps(advertised["parameters"])) == expected
    local = next(d["function"] for d in definitions if d["function"]["name"] == "pensar")
    assert local["description"] == "Organiza passos"


@pytest.mark.parametrize(
    "field", ["properties", "$defs", "patternProperties", "definitions", "dependentSchemas"]
)
@pytest.mark.parametrize("value", [None, [], ["inesperado"], 7, "inesperado", True])
def test_mapa_de_schemas_com_tipo_inesperado_nao_derruba_definitions(hybrid, field, value):
    tools, catalog = hybrid
    expected_count = len(tools.definitions())
    original = next(tool for server, tool in catalog.tool_specs() if server == "notion")
    original["inputSchema"] = {"type": "object", field: value}
    before = copy.deepcopy(original)

    definitions = tools.definitions()

    advertised = next(
        d["function"] for d in definitions if d["function"]["name"] == original["name"]
    )
    assert advertised["parameters"] == before["inputSchema"]
    assert original == before
    assert len(definitions) == expected_count  # uma ferramenta malformada não derruba as demais


@pytest.mark.parametrize("schema", [{}, None])
def test_schema_vazio_ou_ausente_mantem_normalizacao_anterior(hybrid, schema):
    tools, catalog = hybrid
    original = next(tool for server, tool in catalog.tool_specs() if server == "notion")
    original["inputSchema"] = schema

    advertised = next(
        d["function"] for d in tools.definitions() if d["function"]["name"] == original["name"]
    )

    assert advertised["parameters"] == {"type": "object", "properties": {}}
    assert original["inputSchema"] == schema


@pytest.mark.parametrize(
    ("message", "groups"),
    [
        ("Bom dia", set()),
        ("Pesquise na web", {"web", "tavily", "exa", "firecrawl", "openalex", "brave"}),
        ("Busque uma fonte", {"web", "tavily", "exa", "firecrawl", "openalex", "brave"}),
        ("Qual a cotação do dólar?", {"web", "tavily", "exa", "firecrawl", "openalex", "brave"}),
        ("Consulte o CÂMBIO", {"web", "tavily", "exa", "firecrawl", "openalex", "brave"}),
        (
            "Pesquise no Brave por clima em Sao Paulo",
            {"web", "tavily", "exa", "firecrawl", "openalex", "brave"},
        ),
        ("Brave", {"web", "tavily", "exa", "firecrawl", "openalex", "brave"}),
        ("uma página no Notion", {"notion"}),
        ("minhas notas do cofre Obsidian", {"casa", "memoria"}),
        ("agenda, planilha e documento", {"casa"}),
        ("Agende um compromisso amanhã", {"casa"}),
        ("Crie um lembrete para os exercícios", {"casa"}),
        ("Faça um agendamento no Google", {"casa"}),
        ("e-mail no Gmail via Zapier", {"zapier", "casa"}),
        ("DOCUMENTAÇÃO da biblioteca", {"context7"}),
        (
            "Em C:/dev/OpenMontage, procure a versão v5 final em projects/renders e coloque na "
            "pasta principal do One Drive",
            {"casa"},
        ),
        ("Abra o YouTube no navegador", {"casa"}),
        ("Mande para o Codex rodar os testes", {"casa"}),
        ("mova esse arquivo para a lixeira", {"casa"}),
        ("procure final v5", {"casa"}),
        ("procure final v5 em OpenMontage", {"casa"}),
        ("onde está o relatorio? encontre pra mim", {"casa"}),
        ("o que tem em D:\\fotos", {"casa"}),
        ("me manda um print", {"casa"}),
        ("o que está na tela?", {"casa"}),
        ("toca algo no Spotify", {"casa"}),
        (
            "pesquise e salve uma nota",
            {"web", "tavily", "exa", "firecrawl", "openalex", "brave", "casa", "memoria"},
        ),
    ],
)
def test_selecao_por_mensagem(hybrid, message, groups):
    tools, catalog = hybrid
    tools.select_for_message(message)
    expected = {
        tool["name"]
        for server, tool in catalog.tool_specs()
        if server in groups | {"notion", "casa", "google", "tuya"}
    }
    assert _names(tools) == expected | {"pensar", "mais_ferramentas", "execute_code"}


_CHAMADO_LOCALS = {
    name: ("Chamado", {"type": "object"}, lambda arguments: "ok")
    for name in ("chamado_criar", "chamado_status")
}


@pytest.mark.parametrize(
    "message",
    [
        "abre um chamado pro /ligar",
        "abra um chamado: o /ligar não digitou a senha",
        "como está a correção do /ligar",
        "como está o chamado 12",
        "o chamado 12 foi corrigido?",
        "Tá, então cria um PR pra se auto aperfeiçoar nisso aí",
        "quero que você se autocorrija",
        "abre um pull request pra melhorar isso",
    ],
    ids=[
        "abre_chamado",
        "abra_chamado_dois_pontos",
        "correcao_do_ligar",
        "chamado_12",
        "corrigido",
        "pr_auto_aperfeicoar",
        "autocorrija",
        "pull_request",
    ],
)
def test_frase_de_chamado_ativa_o_grupo(hybrid, message):
    _, catalog = hybrid
    tools = HybridTools(catalog, local_tools=_CHAMADO_LOCALS)
    tools.select_for_message(message)
    assert {"chamado_criar", "chamado_status"} <= _names(tools)


def test_chamado_fica_fora_do_prefixo_ate_ser_pedido(hybrid):
    _, catalog = hybrid
    tools = HybridTools(catalog, local_tools=_CHAMADO_LOCALS)
    tools.select_for_message("Bom dia")
    assert not {"chamado_criar", "chamado_status"} & _names(tools)
    tools.run("mais_ferramentas", '{"grupo":"chamados"}')
    assert {"chamado_criar", "chamado_status"} <= _names(tools)


def test_mais_ferramentas_aparece_na_proxima_rodada_e_nao_persiste(hybrid):
    tools, _ = hybrid
    model = _ScriptedModel(
        {
            "tool_calls": [
                {
                    "id": "c1",
                    "function": {"name": "mais_ferramentas", "arguments": '{"grupo":"web"}'},
                }
            ]
        },
        {"content": "Pronto"},
        {"content": "Oi"},
    )
    chat = Conversation(model, tools=tools)
    chat.reply("Olá")
    assert "tavily_search" not in {d["function"]["name"] for d in model.calls[0][1]}
    assert "tavily_search" in {d["function"]["name"] for d in model.calls[1][1]}
    chat.reply("Olá de novo")
    assert "tavily_search" not in {d["function"]["name"] for d in model.calls[2][1]}
    assert "inválido" in tools.run("mais_ferramentas", '{"grupo":"inventado"}')


def test_conversa_mantem_o_prefixo_de_ferramentas_entre_mensagens(hybrid):
    tools, _ = hybrid
    model = _ScriptedModel({"content": "ok"}, {"content": "ok"})
    chat = Conversation(model, tools=tools)
    chat.reply("Veja minha agenda")
    assert "casa_ler" in {d["function"]["name"] for d in model.calls[0][1]}
    chat.reply("Obrigado")
    assert model.calls[0][1] == model.calls[1][1]  # o prefixo do prompt não muda (cache)


def test_todo_catalogo_permitido_continua_acessivel(hybrid):
    tools, catalog = hybrid
    allowed = {(server, tool["name"]) for server, tool in catalog.tool_specs()}
    for group in catalog.server_names():
        tools.begin_message()
        tools.run("mais_ferramentas", json.dumps({"grupo": group}))
        for name in _names(tools) - {"pensar", "mais_ferramentas", "execute_code"}:
            server, tool = tools._direct()[name]
            assert (server, tool["name"]) in allowed
        assert {tool["name"] for server, tool in catalog.tool_specs() if server == group} <= _names(
            tools
        )
    assert {(server, tool["name"]) for server, tool in catalog.tool_specs()} == allowed


def test_ativar_grupo_nao_remove_privacidade_nem_allowlist(tmp_path):
    catalog, transport, _ = _catalog(tmp_path)
    tools = HybridTools(catalog)
    assert tools.run("ler", "{}") == "feito:ler"
    tools.run("mais_ferramentas", '{"grupo":"web"}')
    assert "nuvem bloqueada" in tools.run("tavily_search", "{}")
    tools.run("mais_ferramentas", '{"grupo":"zapier"}')
    assert tools.run("delete_zapier_skill", "{}") == "Ferramenta desconhecida."
    assert "tavily_search" not in _calls(transport)
    tools.hold_private()
    tools.begin_message()
    tools.select_for_message("pesquise")
    assert "nuvem bloqueada" in tools.run("tavily_search", "{}")


def test_selecao_de_escrita_continua_pedindo_cartao():
    from tests.test_mcp_code_mode import FakeMcpTransport, _server

    sent = []
    transport = FakeMcpTransport(tools=[_spec("notion_criar_pagina")])
    gate = WriteGate()
    gate.bind(sent.append)
    catalog = ServerCatalog([_server("notion")], transport=transport, write_gate=gate)
    tools = HybridTools(catalog)
    tools.select_for_message("uma página")
    tools.run("notion_criar_pagina", "{}")
    assert sent
    assert "notion_criar_pagina" not in _calls(transport)


def test_nao_compacta_locais_nem_execute_code_e_preserva_notion_no_casa():
    from tests.test_mcp_code_mode import FakeMcpTransport, _server

    transport = FakeMcpTransport(tools=[_spec("notion_buscar"), _spec("mais_ferramentas")])
    catalog = ServerCatalog([_server()], transport=transport)
    local_schema = {"type": "object", "description": "texto " * 100}
    tools = HybridTools(
        catalog, local_tools={"pensar": ("local " * 100, local_schema, lambda args: "ok")}
    )
    before = tools.definitions()
    assert "notion_buscar" in _names(tools)  # migração PC -> e5 ainda não concluída
    tools.select_for_message("agenda")
    after = tools.definitions()
    assert after[-1] == before[-1]
    assert "casa__mais_ferramentas" in _names(tools)
    assert tools.run("casa__mais_ferramentas", "{}") == "feito:mais_ferramentas"
    local = next(d["function"] for d in after if d["function"]["name"] == "pensar")
    assert local["description"] == "local " * 100
    assert local["parameters"] == local_schema


def test_contexto_mede_reducao_com_mesmo_catalogo(hybrid, record_property):
    tools, catalog = hybrid
    # Projeção original: todas as remotas sem compactação, locais e execute_code intactos.
    baseline = [
        {
            "type": "function",
            "function": {
                "name": name,
                "description": tool["description"],
                "parameters": tool["inputSchema"],
            },
        }
        for name, (_, tool) in tools._direct().items()
    ]
    baseline += [
        definition
        for definition in tools.definitions()
        if definition["function"]["name"] in {"pensar", "execute_code"}
    ]
    chat = Conversation(_ScriptedModel(), tools=tools, system_prompt=tools.system_prompt)

    def measure(label):
        report = chat.describe_context()
        record_property(label, report)
        return int(re.search(r"Ferramentas: (\d+)", report)[1])

    with patch.object(tools, "definitions", return_value=baseline):
        before = measure("antes")
    for group in catalog.server_names():
        tools.run("mais_ferramentas", json.dumps({"grupo": group}))
    compact = measure("compactadas_todas")
    tools.select_for_message("Bom dia")
    core = measure("nucleo")
    tools.select_for_message("Pesquise na web")
    web = measure("web")
    assert core < web < compact < before
    assert core < before / 2


def test_contexto_do_nucleo_com_schemas_reais_do_runtime(tmp_path, record_property):
    from central_ia.agent_tools import AgentTools, thinking_tools
    from central_ia.arquivo_sessao import ArquivoSessao
    from central_ia.e2_restart import RestartGate
    from central_ia.memoria_tools import MemoriaTools
    from central_ia.mcp_http_server import DEMO_TOOLS
    from central_ia.notion_tools import NotionTools
    from central_ia.pc_wake import PcWake

    session_root = tmp_path / "session"
    assert session_root.resolve().is_relative_to(tmp_path.resolve())
    key_path = tmp_path / "ssh-stub"
    key_path.touch()  # PcWake só confere a existência; nenhuma chave real é necessária.
    local = {
        **ArquivoSessao(root=session_root).local_tools(),
        **RestartGate(lambda: "sem execução").local_tools(),
        **PcWake("tester@example.invalid", key_path).local_tools(),
        **thinking_tools(),
        **AgentTools(Mock()).local_tools(),
    }
    registered = {
        "notion": NotionTools("").tools(),
        "casa": DEMO_TOOLS,
        "memoria": MemoriaTools(tmp_path / "memory.db", Mock()).tools(),
    }
    specs = {
        name: [
            {"name": tool.name, "description": tool.description, "inputSchema": tool.input_schema}
            for tool in registered_tools.values()
        ]
        for name, registered_tools in registered.items()
    }
    catalog = ServerCatalog(
        [McpServer(name, f"http://{name}.local/mcp", name, "") for name in specs],
        transport=_PerServer({f"{name}.local": tools for name, tools in specs.items()}),
    )
    tools = HybridTools(catalog, local_tools=local)
    chat = Conversation(_ScriptedModel(), tools=tools, system_prompt=tools.system_prompt)
    before_common = [
        d for d in tools.definitions() if d["function"]["name"] not in {"agora", "memoria_buscar"}
    ]
    with patch.object(tools, "definitions", return_value=before_common):
        record_property("nucleo_antes_perguntas_comuns", chat.describe_context())
    report = chat.describe_context()
    record_property("nucleo_schemas_runtime", report)
    assert int(re.search(r"Ferramentas: (\d+)", report)[1]) < 5000
    assert _names(tools) == set(local) | {
        tool["name"] for server_tools in specs.values() for tool in server_tools
    } | {"mais_ferramentas", "execute_code"}


def test_base_inclui_casa_sem_expor_hora_da_e5():
    servers = [
        McpServer(name, f"http://{name}.local/mcp", name, "") for name in ("casa", "e5", "memoria")
    ]
    transport = _PerServer(
        {
            "casa.local": [_spec("agora"), _spec("obsidian_ler")],
            "e5.local": [_spec("agora")],
            "memoria.local": [_spec("memoria_buscar")],
        }
    )
    tools = HybridTools(ServerCatalog(servers, transport=transport))
    assert _names(tools) == {
        "casa__agora",
        "obsidian_ler",
        "memoria_buscar",
        "mais_ferramentas",
        "execute_code",
    }
    assert tools.run("casa__agora", "{}") == "feito:agora"
