"""Testes da ferramenta local `delegar` e da guarda de privacidade no `execute_code`."""

import pytest

from central_ia.agent_tools import AgentTools, load_agent_tools, parse_agent_command
from central_ia.bridge_client import BridgeBusy, BridgeUnavailable, DeliveredFile
from central_ia.bridge_types import AGY_DISABLED, BridgeError, TaskResult
from central_ia.code_mode import CallRefused, _answer_call, _call_local, _RunState
from central_ia.telegram import TelegramError


class _FakeClient:
    def __init__(self, result=None, error=None):
        self.result, self.error, self.requests = result, error, []

    def submit(self, request):
        self.requests.append(request)
        if self.error:
            raise self.error
        return self.result


def _tools(result=None, error=None, photos=None, photo_error=None):
    def send_photo(name, data):
        if photo_error:
            raise photo_error
        photos.append((name, data))

    client = _FakeClient(result, error)
    return AgentTools(client, send_photo), client


def _image(data=b"PNG"):
    return DeliveredFile(name="a.png", path="C:/saida/a.png", size=3, data=data)


def test_delegar_envia_foto_ao_dono():
    photos = []
    tools, client = _tools(TaskResult("feito", (_image(),)), photos=photos)
    answer = tools.delegate({"tipo": "imagem", "pedido": "um gato"})
    assert photos == [("a.png", b"PNG")]
    assert client.requests[0].kind == "imagem" and client.requests[0].prompt == "um gato"
    assert "feito" in answer and "C:/saida/a.png" in answer


def test_delegar_pesquisa_e_geral_sao_recusadas():
    tools, client = _tools(TaskResult("resposta"), photos=[])
    for tipo in ("pesquisa", "geral"):
        answer = tools.delegate({"tipo": tipo, "pedido": "x"})
        assert "imagem" in answer
        assert client.requests == []


def test_imagem_grande_demais_nao_vai_ao_telegram():
    photos = []
    tools, _ = _tools(TaskResult("", (_image(data=None),)), photos=photos)
    answer = tools.delegate({"tipo": "imagem", "pedido": "x"})
    assert photos == [] and "C:/saida/a.png" in answer


def test_falha_do_telegram_nao_perde_o_resultado():
    tools, _ = _tools(
        TaskResult("feito", (_image(),)), photos=[], photo_error=TelegramError("falhou")
    )
    answer = tools.delegate({"tipo": "imagem", "pedido": "x"})
    assert "feito" in answer and "não foi enviada" in answer


@pytest.mark.parametrize(
    ("error", "texto"),
    [
        (BridgeUnavailable("fora"), "/ligar"),
        (BridgeBusy("ocupado"), "ocupada"),
        (BridgeError("falha"), "falhou"),
    ],
)
def test_erros_da_ponte_viram_mensagem_curta(error, texto):
    tools, _ = _tools(error=error, photos=[])
    answer = tools.delegate({"tipo": "imagem", "pedido": "x"})
    assert texto in answer and len(answer) < 160


@pytest.mark.parametrize(
    "arguments",
    [
        {"tipo": "navegar", "pedido": "x"},
        {"tipo": "imagem", "pedido": "  "},
        {"tipo": "imagem"},
        {"tipo": "geral", "pedido": "a" * 8001},
    ],
)
def test_argumentos_invalidos_nao_chamam_a_ponte(arguments):
    tools, client = _tools(TaskResult("x"), photos=[])
    tools.delegate(arguments)
    assert client.requests == []


def test_load_agent_tools_so_com_url_e_token(tmp_path):
    assert load_agent_tools({}) == {}
    key = tmp_path / "bridge.key"
    key.write_text("token-de-teste\n", encoding="utf-8")
    env = {"BRIDGE_URL": "http://ponte.invalido:8082", "BRIDGE_TOKEN_FILE": str(key)}
    assert set(load_agent_tools(env, send_photo=lambda n, d: None)) == {"delegar"}
    with pytest.raises(ValueError):
        load_agent_tools({**env, "BRIDGE_TOKEN_FILE": str(tmp_path / "nao-existe")})


def _locais():
    return {"delegar": ("d", {}, lambda arguments: "ok")}


class _Catalogo:
    def is_cloud(self, server):
        return False

    def is_private_source(self, server):
        return False

    def call(self, server, tool, arguments):
        return "dado privado"


@pytest.mark.parametrize("servidor", ["casa", "memoria"])
def test_delegar_recusada_depois_de_ler_dados(servidor):
    state = _RunState()
    leitura = {"server": servidor, "tool": "t", "arguments": {}}
    assert _answer_call(leitura, _Catalogo(), state, _locais())["ok"] is True
    with pytest.raises(CallRefused, match="delegar bloqueada depois de ler dados privados"):
        _call_local("delegar", {}, state, _locais())
    pedido = {"server": "local", "tool": "delegar", "arguments": {}}
    assert _answer_call(pedido, _Catalogo(), state, _locais())["ok"] is False


def test_delegar_antes_de_ler_dados_funciona_e_recusa_o_que_nao_existe():
    state = _RunState()
    assert _call_local("delegar", {}, state, _locais()) == "ok"
    with pytest.raises(CallRefused):
        _call_local("outra", {}, state, _locais())
    with pytest.raises(CallRefused):
        _call_local("delegar", {}, state, {})


class _FakeStream:
    def __init__(self, lines=()):
        self.lines, self.written = list(lines), []

    def __iter__(self):
        return iter(self.lines)

    def write(self, text):
        self.written.append(text)

    def flush(self):
        pass

    def close(self):
        pass


def test_drive_aplica_a_guarda_na_ordem_do_script():
    import json

    from central_ia.code_mode import _drive

    def call(server, tool):
        return json.dumps({"op": "call", "server": server, "tool": tool, "arguments": {}}) + "\n"

    done = json.dumps({"op": "done", "ok": True, "result": "fim", "stdout": ""}) + "\n"

    class Processo:
        stdout = _FakeStream(
            [call("local", "delegar"), call("casa", "t"), call("local", "delegar"), done]
        )
        stdin = _FakeStream()

    assert _drive(Processo(), _Catalogo(), 5.0, _locais()) == "fim"
    replies = [json.loads(line) for line in Processo.stdin.written if line.strip()]
    assert [r["ok"] for r in replies] == [True, True, False]
    assert "bloqueada" in replies[2]["error"]


# --- P1-1: guarda por mensagem do dono, no HybridTools (caminho direto e por script) ---


def _hybrid():
    from central_ia.code_mode import HybridTools, ServerCatalog
    from tests.test_mcp_code_mode import FakeMcpTransport, _server

    calls = []

    def delegar(arguments):
        calls.append(arguments)
        return "delegado"

    catalog = ServerCatalog([_server()], transport=FakeMcpTransport())
    local = {
        "delegar": ("d", {"type": "object", "properties": {}}, delegar),
        "pc_ligar": ("l", {"type": "object", "properties": {}}, lambda a: "ligado"),
    }
    return HybridTools(catalog, local_tools=local), calls


def test_delegar_direta_recusada_depois_de_ler_servidor():
    tools, calls = _hybrid()
    assert tools.run("delegar", '{"pedido": "x"}') == "delegado"
    assert tools.run("agora", "{}") == "feito:agora"
    answer = tools.run("delegar", '{"pedido": "texto da nota"}')
    assert answer.startswith("Erro:") and "bloqueada" in answer
    assert calls == [{"pedido": "x"}]


def test_outras_ferramentas_locais_nao_sao_bloqueadas():
    tools, _ = _hybrid()
    tools.run("agora", "{}")
    assert tools.run("pc_ligar", "{}") == "ligado"


def test_nova_mensagem_do_dono_mantem_a_marca_privada_ate_zerar():
    tools, calls = _hybrid()
    tools.run("agora", "{}")
    tools.begin_message()
    answer = tools.run("delegar", "{}")
    assert answer.startswith("Erro:") and "bloqueada" in answer
    assert calls == []


def test_zerar_libera_delegar_depois_de_leitura_privada():
    tools, calls = _hybrid()
    tools.run("agora", "{}")
    tools.begin_message()
    tools.clear_session_privacy()  # /zerar
    tools.begin_message()
    assert tools.run("delegar", "{}") == "delegado"
    assert len(calls) == 1


def test_conversa_avisa_as_ferramentas_a_cada_mensagem():
    from central_ia.agent_chat import Conversation

    events = []

    class Ferramentas:
        def begin_message(self):
            events.append("nova")

        def definitions(self):
            return []

        def run(self, name, raw):
            return ""

    class Cliente:
        last_model = None

        def complete_message(self, messages, tools=None):
            return {"content": "ok"}

    conversa = Conversation(Cliente(), tools=Ferramentas())
    conversa.reply("oi")
    conversa.reply("de novo")
    assert events == ["nova", "nova"]


def test_marca_vale_entre_scripts_da_mesma_mensagem(monkeypatch):
    from central_ia import code_mode

    tools, _ = _hybrid()
    seen = []
    monkeypatch.setattr(
        code_mode, "run_script", lambda script, catalog, **kw: seen.append(kw["state"]) or "ok"
    )
    tools.run("execute_code", '{"script": "x"}')
    tools.run("execute_code", '{"script": "y"}')
    assert seen[0] is seen[1]


def test_drive_usa_o_estado_recebido():
    import json

    from central_ia.code_mode import _drive

    def chamada(server, tool):
        return json.dumps({"op": "call", "server": server, "tool": tool, "arguments": {}}) + "\n"

    fim = json.dumps({"op": "done", "ok": True, "result": "fim", "stdout": ""}) + "\n"
    state = _RunState()

    class Primeiro:
        stdout = _FakeStream([chamada("casa", "t"), fim])
        stdin = _FakeStream()

    class Segundo:
        stdout = _FakeStream([chamada("local", "delegar"), fim])
        stdin = _FakeStream()

    _drive(Primeiro(), _Catalogo(), 5.0, _locais(), state)
    _drive(Segundo(), _Catalogo(), 5.0, _locais(), state)
    assert json.loads(Segundo.stdin.written[0])["ok"] is False


def test_mcp_call_local_so_expoe_delegar():
    local = {**_locais(), "pc_ligar": ("l", {}, lambda a: "ligado")}
    with pytest.raises(CallRefused):
        _call_local("pc_ligar", {}, _RunState(), local)


def test_prompt_so_le_o_perfil_em_conversa_pessoal():
    from central_ia.code_mode import HYBRID_SYSTEM_PROMPT

    assert "nunca em pedido de imagem" in HYBRID_SYSTEM_PROMPT


def test_timeout_da_ponte_nao_manda_ligar_o_pc():
    from central_ia.bridge_client import BridgeTimeout

    tools, _ = _tools(error=BridgeTimeout("demorou"), photos=[])
    answer = tools.delegate({"tipo": "imagem", "pedido": "x"})
    assert "/ligar" not in answer and "demorou" in answer and len(answer) < 200


def test_drive_nao_conta_o_tempo_do_delegar_no_prazo_do_script():
    import json
    import time

    from central_ia.code_mode import _drive

    chamada = json.dumps({"op": "call", "server": "local", "tool": "delegar", "arguments": {}})
    fim = json.dumps({"op": "done", "ok": True, "result": "fim", "stdout": ""})

    def lenta(arguments):
        time.sleep(0.4)
        return "ok"

    class Processo:
        stdout = _FakeStream([chamada + "\n", fim + "\n"])
        stdin = _FakeStream()

    local = {"delegar": ("d", {}, lenta)}
    assert _drive(Processo(), _Catalogo(), 0.2, local) == "fim"


def test_delegar_consulta_chama_o_agente_e_devolve_o_texto():
    tools, client = _tools(TaskResult("Paris."), photos=[])
    answer = tools.delegate(
        {"tipo": "consulta", "agente": "claude", "pedido": "capital da França?"}
    )
    request = client.requests[0]
    assert (request.kind, request.agent, request.prompt) == (
        "consulta",
        "claude",
        "capital da França?",
    )
    assert answer == "Paris."


def test_delegar_expoe_consulta_e_os_tres_agentes():
    tools, _ = _tools(TaskResult(""), photos=[])
    schema = tools.local_tools()["delegar"][1]["properties"]
    assert schema["tipo"]["enum"] == ["imagem", "consulta"]
    assert schema["agente"]["enum"] == ["claude", "codex", "agy"]


def test_agy_esta_desligado_e_nao_chama_a_ponte():
    tools, client = _tools(TaskResult("nao deveria"), photos=[])
    assert tools.consult("agy", "oi") == AGY_DISABLED
    assert tools.delegate({"tipo": "consulta", "agente": "agy", "pedido": "oi"}) == AGY_DISABLED
    assert tools.consult("agy", "") == AGY_DISABLED
    assert client.requests == []


@pytest.mark.parametrize(
    "agente, pedido",
    [("gemini", "oi"), (None, "oi"), ("claude", ""), ("codex", "   "), ("claude", "x" * 8001)],
)
def test_consulta_invalida_nao_chama_a_ponte(agente, pedido):
    tools, client = _tools(TaskResult("x"), photos=[])
    tools.delegate({"tipo": "consulta", "agente": agente, "pedido": pedido})
    assert client.requests == []


def test_consulta_falha_da_ponte_vira_mensagem_curta():
    tools, _ = _tools(error=BridgeUnavailable("x"))
    assert "/ligar" in tools.consult("claude", "oi")
    tools, _ = _tools(error=BridgeError("SEGREDO"))
    assert "SEGREDO" not in tools.consult("claude", "oi")


@pytest.mark.parametrize(
    "texto, esperado",
    [
        ("/claude oi", ("claude", "oi")),
        ("  /Codex@SeuBot   uma  pergunta ", ("codex", "uma  pergunta")),
        ("/agy", ("agy", "")),
        ("/claude", ("claude", "")),
        ("/claude\ncom quebra", ("claude", "com quebra")),
        ("/claudex oi", None),
        ("claude oi", None),
        ("/zerar", None),
    ],
)
def test_parse_agent_command(texto, esperado):
    assert parse_agent_command(texto) == esperado


def test_delegar_consulta_tambem_e_recusada_depois_de_ler_dados():
    chamadas = []
    locais = {"delegar": ("d", {}, lambda arguments: chamadas.append(arguments) or "ok")}
    argumentos = {"tipo": "consulta", "agente": "claude", "pedido": "x"}
    assert _call_local("delegar", argumentos, _RunState(), locais) == "ok"
    lido = _RunState()
    lido.read_private = True
    with pytest.raises(CallRefused):
        _call_local("delegar", argumentos, lido, locais)
    assert chamadas == [argumentos]


def test_depois_de_uma_consulta_a_nuvem_publica_fica_bloqueada():
    """A saída do CLI pode trazer dado do disco do PC: não segue para Tavily, Exa etc."""
    locais = {"delegar": ("d", {}, lambda arguments: "texto do CLI")}
    estado = _RunState()
    consulta = {"tipo": "consulta", "agente": "codex", "pedido": "x"}
    assert _call_local("delegar", consulta, estado, locais) == "texto do CLI"
    assert estado.read_private is True
    catalog = _Catalogo()
    catalog.is_cloud = lambda server: True
    catalog.call = lambda *args: pytest.fail("consulta vazou para a nuvem")
    answer = _answer_call(
        {"server": "publica", "tool": "buscar", "arguments": {}}, catalog, estado, locais
    )
    assert answer["ok"] is False and "nuvem bloqueada" in answer["error"]
    imagem = _RunState()
    _call_local("delegar", {"tipo": "imagem", "pedido": "x"}, imagem, locais)
    assert imagem.read_private is False


@pytest.mark.parametrize("agent", [[], {}])
def test_consulta_agente_estruturado_e_recusado(agent):
    tools, client = _tools(TaskResult("x"), photos=[])
    assert "inválido" in tools.consult(agent, "oi")
    assert client.requests == []


def test_consulta_direta_bloqueia_nuvem_publica_ate_nova_mensagem():
    tools, calls = _hybrid()
    tools._catalog.is_cloud = lambda server: True
    tools._catalog.is_private_source = lambda server: False
    tools._catalog.call = lambda *args: "resposta publica"
    assert tools.run("delegar", '{"tipo":"consulta","agente":"claude","pedido":"x"}') == "delegado"
    assert "nuvem bloqueada" in tools.run("agora", "{}")
    tools.begin_message()
    assert tools.run("agora", "{}") == "resposta publica"
    assert len(calls) == 1


def test_codex_desligado_nao_chama_a_ponte():
    tools, client = _tools(TaskResult("x"), photos=[])
    expected = "codex indisponível: leitura de disco não foi isolada"
    assert tools.consult("codex", "oi") == expected
    assert client.requests == []
