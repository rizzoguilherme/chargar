"""Testes do modo de código MCP: cliente, catálogo, execute_code, laço da conversa e servidor.

Sem rede externa: o transporte é um dublê, exceto no teste ponta a ponta, que sobe o servidor
de referência em 127.0.0.1 numa porta livre.
"""

import http.client
import json
import sys
import tempfile
import threading
import unittest
from pathlib import Path

_SYNTHETIC_KEY = "token-sintetico-0123456789abcdef0123"


def handshake_reply(payload):
    """Resposta dos dublês ao `initialize` e à notificação; `None` para as demais requisições."""
    if payload["method"] == "initialize":
        return 200, json.dumps({"jsonrpc": "2.0", "id": payload["id"], "result": {}}).encode()
    if "id" not in payload:
        return 202, b""
    return None


class FakeMcpTransport:
    """Simula um servidor MCP: anuncia `agora` e responde ao `tools/call` com texto fixo."""

    def __init__(self, *, status=200, tools=None):
        self.status = status
        self.tools = tools if tools is not None else [_AGORA]
        self.requests = []

    def __call__(self, url, headers, body, timeout):
        payload = json.loads(body)
        if self.status != 200:
            self.requests.append((url, headers, payload))
            return self.status, b"{}"
        if (handshake := handshake_reply(payload)) is not None:
            return handshake  # o aperto de mão não entra em `requests`
        self.requests.append((url, headers, payload))
        if payload["method"] == "tools/list":
            result = {"tools": self.tools}
        else:
            name = payload["params"]["name"]
            result = {"content": [{"type": "text", "text": f"feito:{name}"}], "isError": False}
        return 200, json.dumps({"jsonrpc": "2.0", "id": payload["id"], "result": result}).encode()


_AGORA = {
    "name": "agora",
    "description": "Hora local",
    "inputSchema": {"type": "object", "properties": {"zona": {"type": "string"}}},
}


def _server(name="casa", url="http://127.0.0.1:8700/mcp", description="Comandos do PC de casa"):
    from central_ia.mcp_client import McpServer

    return McpServer(name, url, description, _SYNTHETIC_KEY)


class McpHttpClientTests(unittest.TestCase):
    """Protocolo JSON-RPC e tratamento de falhas do cliente."""

    def test_sends_bearer_and_returns_only_text(self):
        from central_ia.mcp_client import McpHttpClient

        transport = FakeMcpTransport()
        client = McpHttpClient(_server(), transport=transport)

        self.assertEqual(client.call_tool("agora", {"zona": "sp"}), "feito:agora")

        _, headers, payload = transport.requests[0]
        self.assertEqual(headers["Authorization"], f"Bearer {_SYNTHETIC_KEY}")
        self.assertEqual(payload["method"], "tools/call")
        self.assertEqual(payload["params"], {"name": "agora", "arguments": {"zona": "sp"}})

    def test_token_stays_out_of_repr(self):
        self.assertNotIn(_SYNTHETIC_KEY, repr(_server()))

    def test_rejects_refused_status_without_body(self):
        from central_ia.mcp_client import McpError, McpHttpClient

        client = McpHttpClient(_server(), transport=FakeMcpTransport(status=401))

        with self.assertRaises(McpError) as caught:
            client.list_tools()
        self.assertIn("HTTP 401", str(caught.exception))

    def test_rejects_mismatched_id_and_tool_errors(self):
        from central_ia.mcp_client import McpError, McpHttpClient

        def wrong_id(url, headers, body, timeout):
            return 200, b'{"jsonrpc":"2.0","id":999,"result":{}}'

        def tool_error(url, headers, body, timeout):
            payload = json.loads(body)
            if (handshake := handshake_reply(payload)) is not None:
                return handshake
            result = {"content": [], "isError": True}
            return 200, json.dumps({"id": payload["id"], "result": result}).encode()

        with self.assertRaises(McpError):
            McpHttpClient(_server(), transport=wrong_id).list_tools()
        from central_ia.mcp_client import McpToolError

        with self.assertRaises(McpToolError):
            McpHttpClient(_server(), transport=tool_error).call_tool("agora", {})


class ConfigTests(unittest.TestCase):
    """Leitura de `MCP_SERVERS_FILE` e do token em arquivo separado."""

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.dir = Path(directory.name)
        self.token_file = self.dir / "casa.token"
        self.token_file.write_text(_SYNTHETIC_KEY + "\n", encoding="utf-8")

    def _write(self, entries):
        path = self.dir / "servers.json"
        path.write_text(json.dumps(entries), encoding="utf-8")
        return {"MCP_SERVERS_FILE": str(path)}

    def _entry(self, **changes):
        entry = {
            "name": "casa",
            "url": "http://100.64.0.2:8700/mcp",
            "description": "Comandos do PC de casa",
            "token_file": str(self.token_file),
        }
        entry.update(changes)
        return entry

    def test_no_file_means_no_servers(self):
        from central_ia.code_mode import build_code_mode, load_servers

        self.assertEqual(load_servers({}), [])
        self.assertIsNone(build_code_mode({}))

    def test_reads_token_from_file_not_from_json(self):
        from central_ia.code_mode import load_servers

        (server,) = load_servers(self._write([self._entry()]))

        self.assertEqual(server.name, "casa")
        self.assertEqual(server.token, _SYNTHETIC_KEY)
        self.assertNotIn(_SYNTHETIC_KEY, json.dumps(self._entry()))

    def test_load_servers_le_header_scheme_cloud(self):
        from central_ia.code_mode import load_servers

        (padrao,) = load_servers(self._write([self._entry()]))
        nuvem = self._entry(url="https://mcp.exa.ai/mcp", header="x-api-key", scheme="", cloud=True)
        (exa,) = load_servers(self._write([nuvem]))

        self.assertEqual(
            (padrao.header, padrao.scheme, padrao.cloud), ("Authorization", "Bearer", False)
        )
        self.assertEqual((exa.header, exa.scheme, exa.cloud), ("x-api-key", "", True))

    def test_load_servers_mantem_a_barra_final_da_url(self):
        from central_ia.code_mode import load_servers

        (server,) = load_servers(
            self._write([self._entry(url="https://mcp.exemplo.invalido/mcp/", cloud=False)])
        )

        self.assertEqual(server.url, "https://mcp.exemplo.invalido/mcp/")

    def test_cloud_ou_header_proprio_exige_https(self):
        from central_ia.code_mode import load_servers

        inseguras = [
            self._entry(url="http://mcp.exa.ai/mcp", header="x-api-key", scheme="", cloud=True),
            self._entry(url="http://mcp.tavily.com/mcp/", cloud=True),
            self._entry(url="http://mcp.exemplo.invalido/mcp", header="x-api-key", scheme=""),
        ]
        for entry in inseguras:
            with self.subTest(url=entry["url"]):
                with self.assertLogs("central_ia.code_mode", "WARNING") as logs:
                    servers = load_servers(self._write([entry]))
                self.assertEqual(servers, [])
                self.assertNotIn(_SYNTHETIC_KEY, "".join(logs.output))

    def test_https_publico_sem_cloud_explicito_e_recusado(self):
        from central_ia.code_mode import load_servers

        for entry in (
            self._entry(url="https://mcp.zapier.com/api/v1/connect"),
            self._entry(name="zap", url="https://mcp.exemplo.invalido/mcp"),
        ):
            with self.subTest(url=entry["url"]):
                with self.assertLogs("central_ia.code_mode", "WARNING"):
                    self.assertEqual(load_servers(self._write([entry])), [])
        explicit = self._entry(url="https://mcp.exemplo.invalido/mcp", cloud=False)
        self.assertEqual(len(load_servers(self._write([explicit]))), 1)

    def test_https_ou_loopback_continuam_validos(self):
        from central_ia.code_mode import load_servers

        entries = [
            self._entry(
                name="exa", url="https://mcp.exa.ai/mcp", header="x-api-key", scheme="", cloud=True
            ),
            self._entry(
                name="local", url="http://127.0.0.1:8700/mcp", header="x-api-key", scheme=""
            ),
            self._entry(name="casa", url="http://100.64.0.2:8700/mcp"),  # Bearer na rede privada
        ]

        self.assertEqual(
            [s.name for s in load_servers(self._write(entries))], ["exa", "local", "casa"]
        )

    def test_load_servers_recusa_header_scheme_e_cloud_invalidos(self):
        from central_ia.code_mode import load_servers

        for changes in (
            {"header": "X-Key\r\nHost: outro"},
            {"header": ""},
            {"header": 5},
            {"scheme": "Bearer\r\nX: y"},
            {"scheme": 7},
            {"cloud": "sim"},
        ):
            with self.subTest(changes=changes):
                with self.assertLogs("central_ia.code_mode", "WARNING") as logs:
                    servers = load_servers(self._write([self._entry(**changes)]))
                self.assertEqual(servers, [])
                self.assertNotIn(_SYNTHETIC_KEY, "".join(logs.output))

    def test_skips_bad_entries_with_objective_warnings(self):
        from central_ia.code_mode import load_servers

        bad_entries = [
            self._entry(name="Casa Nova"),
            self._entry(url="http://user:senha@100.64.0.2:8700/mcp"),
            self._entry(url="ftp://100.64.0.2/mcp"),
            self._entry(description=""),
            self._entry(token_file=str(self.dir / "inexistente.token")),
            self._entry(name="web", token_file=""),
        ]
        for entry in bad_entries:
            with self.subTest(entry=entry.get("name")):
                with self.assertLogs("central_ia.code_mode", "WARNING") as logs:
                    servers = load_servers(self._write([entry]))
                self.assertEqual(servers, [])
                self.assertNotIn(_SYNTHETIC_KEY, "".join(logs.output))

    def test_one_bad_server_does_not_drop_the_others(self):
        from central_ia.code_mode import load_servers

        entries = [self._entry(), self._entry(name="web", token_file="")]
        with self.assertLogs("central_ia.code_mode", "WARNING") as logs:
            servers = load_servers(self._write(entries))

        self.assertEqual([server.name for server in servers], ["casa"])
        self.assertIn("web", "".join(logs.output))

    def test_refuses_file_that_is_not_a_list(self):
        from central_ia.code_mode import CodeModeConfigError, load_servers

        with self.assertRaises(CodeModeConfigError):
            load_servers(self._write({"casa": self._entry()}))


class CatalogTests(unittest.TestCase):
    """`search_tools` e a allowlist de `mcp.call`."""

    def _catalog(self, transport=None):
        from central_ia.code_mode import ServerCatalog

        return ServerCatalog([_server()], transport=transport or FakeMcpTransport())

    def test_describe_lists_modules_and_signatures(self):
        text = self._catalog().describe("")

        self.assertIn("casa: Comandos do PC de casa", text)
        self.assertIn("agora(zona)", text)

    def test_describe_filters_by_term_and_reports_empty(self):
        catalog = self._catalog()

        self.assertIn("casa", catalog.describe("agora"))
        self.assertEqual(catalog.describe("notion"), "Nenhum módulo encontrado para essa busca.")

    def test_describe_searches_tool_descriptions_too(self):
        self.assertIn("agora(zona)", self._catalog().describe("hora"))

    def test_describe_marks_unreachable_server(self):
        from central_ia.mcp_client import McpError

        def down(url, headers, body, timeout):
            raise McpError("Falha de rede ao falar com o servidor MCP")

        self.assertIn("indisponível agora", self._catalog(down).describe(""))

    def test_call_refuses_unknown_server_and_unannounced_tool(self):
        from central_ia.code_mode import CallRefused

        catalog = self._catalog()

        with self.assertRaisesRegex(CallRefused, "servidores: casa"):
            catalog.call("notion", "agora", {})
        with self.assertRaisesRegex(CallRefused, "ferramentas de casa: agora"):
            catalog.call("casa", "apagar_tudo", {})
        with self.assertRaises(CallRefused):
            catalog.call("casa", "../../x", {})

    def test_call_refuses_arguments_the_schema_does_not_accept(self):
        from central_ia.code_mode import CallRefused

        catalog = self._catalog()

        with self.assertRaisesRegex(CallRefused, "esperados: zona"):
            catalog.call("casa", "agora", {"fuso": "x"})
        self.assertTrue(catalog.call("casa", "agora", {"zona": "x"}))
        self.assertTrue(catalog.call("casa", "agora", {}))

    def test_tool_list_is_cached_within_ttl(self):
        from central_ia.code_mode import ServerCatalog

        transport = FakeMcpTransport()
        clock = [0.0]
        catalog = ServerCatalog([_server()], transport=transport, clock=lambda: clock[0])

        catalog.describe("")
        catalog.describe("")
        self.assertEqual(sum(1 for _, _, p in transport.requests if p["method"] == "tools/list"), 1)
        clock[0] = 10_000.0
        catalog.describe("")
        self.assertEqual(sum(1 for _, _, p in transport.requests if p["method"] == "tools/list"), 2)


class _FlakyTransport(FakeMcpTransport):
    """Como o dublê normal, mas levanta `McpError` enquanto `down` for verdadeiro."""

    def __init__(self):
        super().__init__()
        self.down = False

    def __call__(self, url, headers, body, timeout):
        if self.down:
            from central_ia.mcp_client import McpError

            self.requests.append((url, headers, json.loads(body)))
            raise McpError("Falha de rede ao falar com o servidor MCP")
        return super().__call__(url, headers, body, timeout)


class FailureCacheTests(unittest.TestCase):
    """Servidor que falha fica recusado por `FAILURE_TTL_S`, sem tocar a rede."""

    def _setup(self):
        from central_ia.code_mode import ServerCatalog

        transport, clock = _FlakyTransport(), [0.0]
        catalog = ServerCatalog([_server()], transport=transport, clock=lambda: clock[0])
        catalog.call("casa", "agora", {})  # aquece a lista de ferramentas
        transport.requests.clear()
        return catalog, transport, clock

    def test_servidor_que_falhou_nao_e_chamado_por_30s(self):
        from central_ia.code_mode import CallRefused
        from central_ia.mcp_client import McpError

        catalog, transport, clock = self._setup()
        transport.down = True
        with self.assertRaises(McpError):
            catalog.call("casa", "agora", {})
        calls = len(transport.requests)

        clock[0] = 10.0
        with self.assertRaisesRegex(CallRefused, "servidor casa indisponível"):
            catalog.call("casa", "agora", {})
        self.assertIn("indisponível agora", catalog.describe(""))
        self.assertEqual(len(transport.requests), calls)

    def test_tenta_de_novo_depois_do_prazo(self):
        from central_ia.mcp_client import McpError

        catalog, transport, clock = self._setup()
        transport.down = True
        with self.assertRaises(McpError):
            catalog.call("casa", "agora", {})
        transport.down = False

        clock[0] = 31.0
        self.assertEqual(catalog.call("casa", "agora", {}), "feito:agora")

    def test_sucesso_limpa_a_falha(self):
        from central_ia.mcp_client import McpError

        catalog, transport, clock = self._setup()
        transport.down = True
        with self.assertRaises(McpError):
            catalog.call("casa", "agora", {})
        transport.down = False
        clock[0] = 31.0
        catalog.call("casa", "agora", {})  # sucesso

        transport.down = True
        clock[0] = 32.0  # menos de 30 s da falha antiga, mas ela foi limpa
        with self.assertRaises(McpError):  # tenta a rede de novo (nova falha, não recusa)
            catalog.call("casa", "agora", {})

    def test_falha_na_lista_tambem_conta(self):
        from central_ia.code_mode import ServerCatalog

        transport, clock = _FlakyTransport(), [0.0]
        transport.down = True
        catalog = ServerCatalog([_server()], transport=transport, clock=lambda: clock[0])
        catalog.describe("")
        calls = len(transport.requests)

        clock[0] = 10.0
        catalog.describe("")
        self.assertEqual(len(transport.requests), calls)
        clock[0] = 31.0
        catalog.describe("")
        self.assertGreater(len(transport.requests), calls)


class CallTimeoutTests(unittest.TestCase):
    """Chamar ferramenta demora mais que listar; atraso na resposta não pausa o servidor."""

    def _catalog(self, failure):
        from central_ia.code_mode import ServerCatalog

        calls = {"n": 0}

        def transport(url, headers, body, timeout):
            payload = json.loads(body)
            if (handshake := handshake_reply(payload)) is not None:
                return handshake
            if payload["method"] == "tools/list":
                result = {"tools": [_AGORA]}
            else:
                calls["n"] += 1
                if calls["n"] == 1:
                    raise failure
                result = {"content": [{"type": "text", "text": "ok"}], "isError": False}
            return 200, json.dumps(
                {"jsonrpc": "2.0", "id": payload["id"], "result": result}
            ).encode()

        return ServerCatalog([_server()], transport=transport)

    def test_falha_de_leitura_na_chamada_nao_poe_servidor_em_pausa(self):
        from central_ia.mcp_client import McpReadError

        catalog = self._catalog(McpReadError("sem resposta a tempo"))

        with self.assertRaises(McpReadError):
            catalog.call("casa", "agora", {})

        self.assertEqual(catalog.call("casa", "agora", {}), "ok")

    def test_erro_da_ferramenta_nao_poe_servidor_em_pausa(self):
        from central_ia.mcp_client import McpToolError

        catalog = self._catalog(McpToolError("a acao falhou"))

        with self.assertRaises(McpToolError):
            catalog.call("casa", "agora", {})

        self.assertEqual(catalog.call("casa", "agora", {}), "ok")

    def test_falha_de_conexao_continua_pondo_servidor_em_pausa(self):
        from central_ia.code_mode import CallRefused
        from central_ia.mcp_client import McpError

        catalog = self._catalog(McpError("Falha de rede ao falar com o servidor MCP"))

        with self.assertRaises(McpError):
            catalog.call("casa", "agora", {})

        with self.assertRaises(CallRefused):
            catalog.call("casa", "agora", {})

    def test_timeouts_do_catalogo(self):
        from central_ia.code_mode import ServerCatalog

        seen = {}

        def transport(url, headers, body, timeout):
            payload = json.loads(body)
            if (handshake := handshake_reply(payload)) is not None:
                return handshake
            seen[payload["method"]] = timeout
            result = {"tools": [_AGORA]} if payload["method"] == "tools/list" else {"content": []}
            return 200, json.dumps({"id": payload["id"], "result": result}).encode()

        ServerCatalog([_server()], transport=transport).call("casa", "agora", {})

        self.assertEqual((seen["tools/list"], seen["tools/call"]), (10.0, 45.0))


class ToolCallLogTests(unittest.TestCase):
    """Cada chamada de ferramenta gera uma linha de diagnóstico sem argumentos nem respostas."""

    _DADO_PESSOAL = "cpf 123.456.789-00"

    def _catalog(self, *, fail=False):
        from central_ia.code_mode import ServerCatalog
        from central_ia.mcp_client import McpError

        def transport(url, headers, body, timeout):
            payload = json.loads(body)
            if (handshake := handshake_reply(payload)) is not None:
                return handshake
            if payload["method"] == "tools/list":
                result = {"tools": [_AGORA]}
            elif fail:
                raise McpError(self._DADO_PESSOAL)
            else:
                result = {
                    "content": [{"type": "text", "text": self._DADO_PESSOAL}],
                    "isError": False,
                }
            reply = {"jsonrpc": "2.0", "id": payload["id"], "result": result}
            return 200, json.dumps(reply).encode()

        return ServerCatalog([_server()], transport=transport)

    def test_log_de_chamada_sem_argumentos_nem_resposta(self):
        catalog = self._catalog()

        with self.assertLogs("central_ia.code_mode", level="INFO") as logs:
            catalog.call("casa", "agora", {"zona": self._DADO_PESSOAL})

        text = " | ".join(logs.output)
        self.assertRegex(text, r"ferramenta servidor=casa nome=agora ms=\d+ resultado=ok")
        self.assertNotIn("123.456", text)

    def test_falha_do_servidor_vira_erro_sem_a_mensagem(self):
        from central_ia.mcp_client import McpError

        catalog = self._catalog(fail=True)

        with self.assertLogs("central_ia.code_mode", level="INFO") as logs:
            with self.assertRaises(McpError):
                catalog.call("casa", "agora", {})

        text = " | ".join(logs.output)
        self.assertRegex(text, r"servidor=casa nome=agora ms=\d+ resultado=erro")
        self.assertNotIn("123.456", text)

    def test_chamada_recusada_nao_registra_nome_inventado(self):
        from central_ia.code_mode import CallRefused

        catalog = self._catalog()

        with self.assertLogs("central_ia.code_mode", level="INFO") as logs:
            with self.assertRaises(CallRefused):
                catalog.call("casa", "apagar_tudo", {})
            with self.assertRaises(CallRefused):
                catalog.call("cpf 123.456.789-00", "x y", {})

        text = " | ".join(logs.output)
        self.assertIn("servidor=casa nome=?", text)
        self.assertEqual(text.count("resultado=recusada"), 2)
        self.assertIn("servidor=? nome=?", text)
        self.assertNotIn("123.456", text)

    def test_nome_inventado_que_passa_na_regex_nao_vai_ao_log(self):
        from central_ia.code_mode import CallRefused

        catalog = self._catalog()

        with self.assertLogs("central_ia.code_mode", level="INFO") as logs:
            with self.assertRaises(CallRefused):
                catalog.call("casa", "cpf_12345678900", {})  # nome válido pela regex, mas inventado
            catalog.call("casa", "agora", {})  # nome anunciado continua aparecendo

        text = " | ".join(logs.output)
        self.assertNotIn("12345678900", text)
        self.assertIn("servidor=casa nome=? ms=", text)
        self.assertRegex(text, r"servidor=casa nome=agora ms=\d+ resultado=ok")

    def test_excecao_inesperada_na_validacao_gera_linha_de_erro(self):
        from central_ia.code_mode import ServerCatalog

        def transport(url, headers, body, timeout):
            raise RuntimeError(self._DADO_PESSOAL)

        catalog = ServerCatalog([_server()], transport=transport)

        with self.assertLogs("central_ia.code_mode", level="INFO") as logs:
            with self.assertRaises(RuntimeError):
                catalog.call("casa", "agora", {})

        text = " | ".join(logs.output)
        self.assertRegex(text, r"servidor=casa nome=\? ms=\d+ resultado=erro")
        self.assertNotIn("123.456", text)

    def test_ferramenta_local_tambem_registra(self):
        from central_ia.code_mode import HybridTools, ServerCatalog

        def boom(arguments):
            raise ValueError(self._DADO_PESSOAL)

        local = {
            "ok_local": ("d", {"type": "object", "properties": {}}, lambda a: self._DADO_PESSOAL),
            "boom": ("d", {"type": "object", "properties": {}}, boom),
        }
        tools = HybridTools(
            ServerCatalog([_server()], transport=FakeMcpTransport()), local_tools=local
        )

        with self.assertLogs("central_ia.code_mode", level="INFO") as logs:
            tools.run("ok_local", json.dumps({"x": self._DADO_PESSOAL}))
            tools.run("boom", "{}")

        text = " | ".join(logs.output)
        self.assertRegex(text, r"servidor=local nome=ok_local ms=\d+ resultado=ok")
        self.assertRegex(text, r"servidor=local nome=boom ms=\d+ resultado=erro")
        self.assertNotIn("123.456", text)


@unittest.skipIf(sys.platform == "win32", "precisa de Linux (módulo resource)")
class ExecuteCodeTests(unittest.TestCase):
    """Roda scripts no processo filho de verdade, com o catálogo de dublê."""

    def _run(self, script, timeout=10.0):
        from central_ia.code_mode import ServerCatalog, run_script

        catalog = ServerCatalog([_server()], transport=FakeMcpTransport())
        return run_script(script, catalog, timeout=timeout)

    def test_returns_only_final_result(self):
        self.assertEqual(self._run('result = "Sucesso"'), "Sucesso")

    def test_script_calls_mcp_through_the_catalog(self):
        script = 'result = mcp.call("casa", "agora", {"zona": "sp"})'

        self.assertEqual(self._run(script), "feito:agora")

    def test_last_call_reply_is_returned_when_script_sets_no_result(self):
        # Sem `result`, o modelo perdia a recusa ou o erro da ferramenta e alegava sucesso.
        self.assertEqual(self._run('mcp.call("casa", "agora", {})'), "feito:agora")

    def test_explicit_result_wins_over_last_call_reply(self):
        self.assertEqual(self._run('mcp.call("casa", "agora", {})\nresult = "meu"'), "meu")

    def test_structured_result_is_serialized(self):
        self.assertEqual(self._run('result = {"ok": 1}'), '{"ok": 1}')

    def test_print_goes_to_captured_output_not_to_the_channel(self):
        text = self._run('print("oi")\nresult = 2')

        self.assertEqual(text, "2\nSaída: oi")

    def test_reports_error_type_only_for_failed_script(self):
        self.assertEqual(self._run("x = 1 / 0"), "Erro: ZeroDivisionError: division by zero")

    def test_import_mcp_works_like_the_preloaded_name(self):
        text = self._run('import mcp\nresult = mcp.call("casa", "agora", {})')

        self.assertEqual(text, "feito:agora")

    def test_refused_call_fails_the_script(self):
        text = self._run('mcp.call("notion", "agora")')

        self.assertTrue(text.startswith("Erro: RuntimeError: servidor desconhecido"))

    def test_call_limit_per_script(self):
        text = self._run('for i in range(21):\n    mcp.call("casa", "agora")')

        self.assertIn("limite de chamadas", text)

    def test_timeout_kills_the_child(self):
        text = self._run("while True:\n    pass", timeout=1.0)

        self.assertIn("tempo limite", text)

    def test_empty_and_oversized_scripts_are_refused_before_running(self):
        self.assertEqual(self._run("   "), "Script vazio.")
        self.assertIn("acima de 8000", self._run("x = 1\n" * 2000))

    def test_child_gets_no_environment_secrets(self):
        from central_ia.code_mode import _CHILD_ENV

        self.assertEqual(set(_CHILD_ENV), {"PATH", "PYTHONIOENCODING"})


class HybridToolsTests(unittest.TestCase):
    """Modo híbrido: ferramentas diretas mais `execute_code`."""

    def _tools(self, *servers, tools=None):
        from central_ia.code_mode import HybridTools, ServerCatalog

        catalog = ServerCatalog(
            list(servers) or [_server()], transport=FakeMcpTransport(tools=tools)
        )
        return HybridTools(catalog)

    def test_definitions_list_server_tools_then_execute_code(self):
        tools = self._tools()
        tools.select_for_message("agenda")
        definitions = tools.definitions()

        self.assertEqual(
            [d["function"]["name"] for d in definitions],
            ["agora", "mais_ferramentas", "execute_code"],
        )
        self.assertEqual(
            definitions[0]["function"]["parameters"]["properties"], {"zona": {"type": "string"}}
        )
        self.assertIn("servidores: casa", definitions[-1]["function"]["description"])

    _ABRIR = {
        "name": "pc_abrir",
        "description": "Abre app ou site no PC",
        "inputSchema": {"type": "object", "properties": {"alvo": {"type": "string"}}},
    }

    def _focus_tools(self):
        return self._tools(tools=[_AGORA, self._ABRIR, {**_AGORA, "name": "pc_print"}])

    def test_open_request_offers_only_pc_abrir_and_forces_the_call(self):
        tools = self._focus_tools()
        tools.select_for_message("abra o Google para mim")

        self.assertEqual([d["function"]["name"] for d in tools.definitions()], ["pc_abrir"])
        self.assertTrue(tools.forced_tool_call)

    def test_compound_or_other_requests_keep_the_full_set(self):
        tools = self._focus_tools()
        for text in ("abra o Google e pesquise gatos", "que horas sao?", "oi"):
            tools.select_for_message(text)
            names = [d["function"]["name"] for d in tools.definitions()]
            self.assertIn("execute_code", names, text)
            self.assertFalse(tools.forced_tool_call, text)

    def test_focus_falls_back_when_the_tool_is_missing_from_the_catalog(self):
        tools = self._tools()  # só `agora`: pc_abrir não existe
        tools.select_for_message("abra o Google")

        self.assertIn("execute_code", [d["function"]["name"] for d in tools.definitions()])
        self.assertFalse(tools.forced_tool_call)

    def test_focus_ends_with_the_next_message(self):
        tools = self._focus_tools()
        tools.select_for_message("abra o Google")
        tools.begin_message()

        self.assertFalse(tools.forced_tool_call)

    def test_base_prefix_is_identical_with_and_without_keywords(self):
        tools = self._tools(_server("casa"), _server("notion", "http://127.0.0.1:8702/mcp"))
        tools.select_for_message("oi")
        quiet = tools.definitions()
        tools.select_for_message("abrir youtube")

        self.assertEqual(tools.definitions(), quiet)

    def test_extra_groups_come_after_the_base_in_fixed_order(self):
        tools = self._tools(_server("zeta"), _server("casa", "http://127.0.0.1:8700/mcp"))
        tools.select_for_message("oi")
        base = [d["function"]["name"] for d in tools.definitions()]
        tools.run("mais_ferramentas", '{"grupo":"zeta"}')
        names = [d["function"]["name"] for d in tools.definitions()]

        self.assertEqual(names[: len(base) - 2], base[:-2])  # só entra depois da base
        self.assertEqual(names[-2:], ["mais_ferramentas", "execute_code"])

    def test_clear_returns_selection_to_the_base(self):
        tools = self._tools(_server("zeta"), _server("casa", "http://127.0.0.1:8700/mcp"))
        quiet = tools.definitions()
        tools.run("mais_ferramentas", '{"grupo":"zeta"}')
        self.assertNotEqual(tools.definitions(), quiet)

        tools.clear_session_privacy()

        self.assertEqual(tools.definitions(), quiet)

    def test_same_tool_name_on_two_servers_gets_a_prefix(self):
        tools = self._tools(_server("casa"), _server("sitio", "http://127.0.0.1:8701/mcp"))
        tools.select_for_message("agenda")
        self.assertIn("casa__agora", [d["function"]["name"] for d in tools.definitions()])
        tools.run("mais_ferramentas", '{"grupo":"sitio"}')

        names = [d["function"]["name"] for d in tools.definitions()]

        self.assertEqual(names, ["casa__agora", "sitio__agora", "mais_ferramentas", "execute_code"])

    def test_direct_call_runs_the_tool_and_validates_arguments(self):
        tools = self._tools()

        self.assertEqual(tools.run("agora", '{"zona": "sp"}'), "feito:agora")
        self.assertIn("esperados: zona", tools.run("agora", '{"fuso": "x"}'))

    def test_bad_input_becomes_text(self):
        tools = self._tools()

        self.assertEqual(tools.run("agora", "nao-json"), "Argumentos inválidos.")
        self.assertEqual(tools.run("agora", "[1]"), "Argumentos inválidos.")
        self.assertEqual(tools.run("apagar", "{}"), "Ferramenta desconhecida.")

    def test_direct_result_is_clipped(self):
        big = [{"name": "grande", "description": "x", "inputSchema": {"type": "object"}}]

        class Wide(FakeMcpTransport):
            def __call__(self, url, headers, body, timeout):
                status, raw = super().__call__(url, headers, body, timeout)
                return status, raw.replace(b"feito:grande", b"a" * 20000)

        from central_ia.code_mode import HybridTools, ServerCatalog

        catalog = ServerCatalog([_server()], transport=Wide(tools=big))

        self.assertEqual(len(HybridTools(catalog).run("grande", "{}")), 8000)

    def test_build_code_mode_picks_hybrid_only_when_asked(self):
        import tempfile
        from pathlib import Path

        from central_ia.code_mode import CodeModeTools, HybridTools, build_code_mode

        with tempfile.TemporaryDirectory() as folder:
            token = Path(folder, "token")
            token.write_text(_SYNTHETIC_KEY, encoding="utf-8")
            servers = Path(folder, "servers.json")
            servers.write_text(
                json.dumps(
                    [
                        {
                            "name": "casa",
                            "url": "http://127.0.0.1:8700/mcp",
                            "description": "Comandos do PC",
                            "token_file": str(token),
                        }
                    ]
                ),
                encoding="utf-8",
            )
            base = {"MCP_SERVERS_FILE": str(servers)}

            self.assertIsInstance(build_code_mode(base), CodeModeTools)
            self.assertIsInstance(build_code_mode({**base, "MCP_MODE": "hibrido"}), HybridTools)

    def test_each_mode_has_its_own_system_prompt(self):
        from central_ia.code_mode import CODE_MODE_SYSTEM_PROMPT, HYBRID_SYSTEM_PROMPT

        self.assertNotEqual(CODE_MODE_SYSTEM_PROMPT, HYBRID_SYSTEM_PROMPT)
        self.assertEqual(self._tools().system_prompt, HYBRID_SYSTEM_PROMPT)

    def test_prompts_explain_vault_relative_paths(self):
        from central_ia.code_mode import CODE_MODE_SYSTEM_PROMPT, HYBRID_SYSTEM_PROMPT

        for prompt in (CODE_MODE_SYSTEM_PROMPT, HYBRID_SYSTEM_PROMPT):
            self.assertIn("relativos à raiz do cofre", prompt)
            self.assertIn("obsidian_listar", prompt)
            self.assertIn("memoria_buscar", prompt)


class CodeModeToolsTests(unittest.TestCase):
    """As duas ferramentas expostas ao modelo, com entrada inválida tratada como texto."""

    def setUp(self):
        from central_ia.code_mode import CodeModeTools, ServerCatalog

        catalog = ServerCatalog([_server()], transport=FakeMcpTransport())
        self.tools = CodeModeTools(catalog)

    def test_definitions_expose_only_two_tools(self):
        names = [d["function"]["name"] for d in self.tools.definitions()]

        self.assertEqual(names, ["search_tools", "execute_code"])

    def test_definitions_are_copies(self):
        self.tools.definitions()[0]["function"]["name"] = "outra"

        self.assertEqual(self.tools.definitions()[0]["function"]["name"], "search_tools")

    def test_invalid_arguments_return_text(self):
        self.assertEqual(self.tools.run("execute_code", "não é json"), "Argumentos inválidos.")
        self.assertEqual(self.tools.run("execute_code", "[1]"), "Argumentos inválidos.")
        self.assertEqual(self.tools.run("apagar", "{}"), "Ferramenta desconhecida.")


class _ScriptedModel:
    """Modelo de mentira: devolve as respostas dadas, em ordem, e guarda o que recebeu."""

    def __init__(self, *responses):
        self.responses = list(responses)
        self.calls = []
        self.last_model = "modelo-sintetico"

    def complete(self, messages):
        return self.complete_message(messages)["content"]

    def complete_message(self, messages, tools=None):
        self.calls.append((list(messages), tools))
        return self.responses.pop(0)


class _RecordingTools:
    """Ferramentas de mentira que registram as chamadas e devolvem texto fixo."""

    def __init__(self):
        self.runs = []

    def definitions(self):
        return [{"type": "function", "function": {"name": "search_tools"}}]

    def run(self, name, raw_arguments):
        self.runs.append((name, raw_arguments))
        return f"resultado de {name}"


def _tool_call(call_id, name, arguments):
    return {
        "id": call_id,
        "type": "function",
        "function": {"name": name, "arguments": json.dumps(arguments)},
    }


class ConversationToolLoopTests(unittest.TestCase):
    """O laço de chamadas de ferramenta do `Conversation`."""

    def test_runs_tool_calls_then_returns_final_text(self):
        from central_ia.agent_chat import Conversation

        model = _ScriptedModel(
            {
                "role": "assistant",
                "content": None,
                "tool_calls": [_tool_call("c1", "search_tools", {"query": "casa"})],
            },
            {"role": "assistant", "content": "A casa está pronta."},
        )
        tools = _RecordingTools()

        answer = Conversation(model, tools=tools).reply("como está a casa?")

        self.assertEqual(answer, "A casa está pronta.")
        self.assertEqual(tools.runs, [("search_tools", '{"query": "casa"}')])
        second_messages = model.calls[1][0]
        self.assertEqual(second_messages[-1]["role"], "tool")
        self.assertEqual(second_messages[-1]["tool_call_id"], "c1")
        self.assertEqual(second_messages[-1]["content"], "resultado de search_tools")

    def test_only_final_text_enters_history(self):
        from central_ia.agent_chat import Conversation

        model = _ScriptedModel(
            {
                "role": "assistant",
                "content": "",
                "tool_calls": [_tool_call("c1", "search_tools", {"query": "x"})],
            },
            {"role": "assistant", "content": "primeira"},
            {"role": "assistant", "content": "segunda"},
        )
        conversation = Conversation(model, tools=_RecordingTools())

        conversation.reply("um")
        conversation.reply("dois")

        history = model.calls[2][0]
        roles = [m["role"] for m in history]
        self.assertEqual(roles, ["system", "user", "assistant", "user"])
        self.assertNotIn("tool_calls", json.dumps(history))

    def test_round_limit_forces_a_final_answer_without_tools(self):
        from central_ia.agent_chat import Conversation

        looping = {
            "role": "assistant",
            "content": "",
            "tool_calls": [_tool_call("c", "search_tools", {"query": "x"})],
        }
        model = _ScriptedModel(*[looping] * 8, {"role": "assistant", "content": "Resposta final."})

        reply = Conversation(model, tools=_RecordingTools()).reply("oi")

        self.assertEqual(reply, "Resposta final.")
        self.assertEqual(len(model.calls), 9)
        self.assertIsNone(model.calls[-1][1])  # a última chamada não oferece ferramentas

    def test_empty_text_after_tools_is_asked_for_once(self):
        from central_ia.agent_chat import Conversation

        model = _ScriptedModel(
            {
                "role": "assistant",
                "content": "",
                "tool_calls": [_tool_call("c1", "search_tools", {"query": "x"})],
            },
            {"role": "assistant", "content": ""},
            {"role": "assistant", "content": "Pronto: 42."},
        )

        answer = Conversation(model, tools=_RecordingTools()).reply("some")

        self.assertEqual(answer, "Pronto: 42.")
        self.assertEqual(model.calls[2][0][-1]["role"], "user")

    def test_empty_text_twice_after_tools_fails(self):
        from central_ia.agent_chat import ChatError, Conversation

        call = {
            "role": "assistant",
            "content": "",
            "tool_calls": [_tool_call("c1", "search_tools", {"query": "x"})],
        }
        empty = {"role": "assistant", "content": ""}
        model = _ScriptedModel(call, empty, empty)

        with self.assertRaises(ChatError):
            Conversation(model, tools=_RecordingTools()).reply("some")

    def test_empty_text_without_tool_use_fails(self):
        from central_ia.agent_chat import ChatError, Conversation

        model = _ScriptedModel({"role": "assistant", "content": ""})

        with self.assertRaises(ChatError):
            Conversation(model, tools=_RecordingTools()).reply("oi")

    def test_malformed_tool_calls_are_refused(self):
        from central_ia.agent_chat import ChatError, Conversation

        model = _ScriptedModel({"role": "assistant", "tool_calls": [{"id": 7}]})

        with self.assertRaises(ChatError):
            Conversation(model, tools=_RecordingTools()).reply("oi")

    def test_without_tools_the_plain_path_is_used(self):
        from central_ia.agent_chat import Conversation

        class _Plain:
            def complete(self, messages):
                return "simples"

        self.assertEqual(Conversation(_Plain()).reply("oi"), "simples")

    def test_custom_system_prompt_is_sent(self):
        from central_ia.agent_chat import Conversation

        model = _ScriptedModel({"role": "assistant", "content": "ok"})

        Conversation(model, tools=_RecordingTools(), system_prompt="PROMPT-X").reply("oi")

        self.assertEqual(model.calls[0][0][0], {"role": "system", "content": "PROMPT-X"})
        self.assertEqual(model.calls[0][1][0]["function"]["name"], "search_tools")


@unittest.skipIf(sys.platform == "win32", "precisa de Linux (módulo resource)")
class ReferenceServerEndToEndTests(unittest.TestCase):
    """Cliente real -> servidor de referência em 127.0.0.1: a cadeia inteira, sem dublê."""

    @classmethod
    def setUpClass(cls):
        from central_ia.mcp_http_server import DEMO_TOOLS, create_server

        cls.server = create_server("127.0.0.1", 0, _SYNTHETIC_KEY, DEMO_TOOLS)
        cls.port = cls.server.server_address[1]
        thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        thread.start()
        cls.addClassCleanup(thread.join, 5)
        cls.addClassCleanup(cls.server.server_close)
        cls.addClassCleanup(cls.server.shutdown)

    def _catalog(self):
        from central_ia.code_mode import ServerCatalog

        url = f"http://127.0.0.1:{self.port}/mcp"
        return ServerCatalog([_server(url=url, description="Hora do PC")])

    def test_search_and_execute_over_real_http(self):
        from central_ia.code_mode import run_script

        catalog = self._catalog()

        self.assertIn("agora()", catalog.describe("hora"))
        hora = run_script('result = mcp.call("casa", "agora")', catalog, timeout=10.0)
        self.assertRegex(hora, r"^\d{4}-\d{2}-\d{2}T")

    def test_wrong_token_is_refused(self):
        from central_ia.mcp_client import McpError, McpHttpClient, McpServer

        url = f"http://127.0.0.1:{self.port}/mcp"
        client = McpHttpClient(McpServer("casa", url, "x", "outro-token-0123456789abcdef0123"))

        with self.assertRaises(McpError):
            client.list_tools()

    def _post(self, path, body, token=_SYNTHETIC_KEY):
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        headers = {"Content-Type": "application/json"}
        if token is not None:
            headers["Authorization"] = f"Bearer {token}"
        connection.request("POST", path, body=json.dumps(body), headers=headers)
        response = connection.getresponse()
        raw = response.read()
        connection.close()
        return response.status, json.loads(raw) if raw else None

    def test_protocol_edges(self):
        self.assertEqual(self._post("/outro", {}, token=_SYNTHETIC_KEY)[0], 404)
        self.assertEqual(self._post("/mcp", {"jsonrpc": "2.0", "id": 1}, token=None)[0], 401)

        status, body = self._post("/mcp", {"jsonrpc": "2.0", "method": "notifications/x"})
        self.assertEqual((status, body), (202, None))

        _, body = self._post("/mcp", {"jsonrpc": "2.0", "id": 2, "method": "nada"})
        self.assertEqual(body["error"]["code"], -32601)

        _, body = self._post(
            "/mcp",
            {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": 5}},
        )
        self.assertEqual(body["error"]["code"], -32602)


class ReferenceServerUnitTests(unittest.TestCase):
    """Regras do servidor que não precisam de socket."""

    def test_tool_failure_is_reported_without_details(self):
        from central_ia.mcp_http_server import Tool, dispatch

        def broken(arguments):
            raise ValueError("segredo interno do PC")

        tools = {"x": Tool("x", "x", {"type": "object"}, broken)}

        reply = dispatch(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {"name": "x", "arguments": {}},
            },
            tools,
        )

        self.assertTrue(reply["result"]["isError"])
        self.assertNotIn("segredo", json.dumps(reply))

    def test_invalid_envelope_is_rejected(self):
        from central_ia.mcp_http_server import dispatch

        self.assertEqual(dispatch("texto", {})["error"]["code"], -32600)

    def test_main_requires_token_file(self):
        from central_ia.mcp_http_server import main

        with self.assertRaises(SystemExit):
            main({})


class RuntimeWiringTests(unittest.TestCase):
    """O modo de código só entra na conversa do Telegram quando há servidores configurados."""

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        self.key = root / "bot.key"
        self.key.write_text("chave-sintetica-0123456789abcdef", encoding="utf-8")
        self.token = root / "casa.token"
        self.token.write_text(_SYNTHETIC_KEY, encoding="utf-8")
        self.servers = root / "servers.json"
        self.servers.write_text(
            json.dumps(
                [
                    {
                        "name": "casa",
                        "url": "http://100.64.0.2:8700/mcp",
                        "description": "Comandos do PC de casa",
                        "token_file": str(self.token),
                    }
                ]
            ),
            encoding="utf-8",
        )
        self.base = {"OMNIROUTE_URL": "http://127.0.0.1:20128", "OMNIROUTE_KEY_FILE": str(self.key)}

    def test_code_mode_off_without_servers_file(self):
        from central_ia.telegram_runtime import _build_conversation

        conversation = _build_conversation(self.base)

        self.assertIsNone(conversation._tools)

    def test_code_mode_on_with_servers_file(self):
        from central_ia.code_mode import CODE_MODE_SYSTEM_PROMPT
        from central_ia.telegram_runtime import _build_conversation

        conversation = _build_conversation({**self.base, "MCP_SERVERS_FILE": str(self.servers)})

        self.assertIsNotNone(conversation._tools)
        self.assertEqual(conversation._system_prompt, CODE_MODE_SYSTEM_PROMPT)


class SandboxCommandTests(unittest.TestCase):
    """Com `MCP_SANDBOX=docker` o filho vira `docker run` isolado; sem a variável, roda no host."""

    def _command(self, env):
        from unittest import mock

        from central_ia.code_mode import _spawn

        with (
            mock.patch.dict("os.environ", env, clear=True),
            mock.patch("subprocess.Popen") as popen,
        ):
            _spawn("result = 1", Path("."), 30.0, "code-mode-x")
        return popen.call_args

    def test_host_by_default(self):
        call = self._command({})

        self.assertNotIn("docker", call.args[0][0])
        self.assertIsNotNone(call.kwargs["env"])

    def test_docker_has_no_network_no_volume_read_only(self):
        call = self._command({"MCP_SANDBOX": "docker"})
        command = call.args[0]

        self.assertEqual(command[:3], ["docker", "run", "--rm"])
        for flag in ("--network", "--read-only", "--cap-drop", "--pids-limit", "--memory"):
            self.assertIn(flag, command)
        self.assertEqual(command[command.index("--network") + 1], "none")
        self.assertNotIn("-v", command)
        self.assertNotIn("--volume", command)
        self.assertIn("python:3.12-slim", command)
        self.assertIsNone(call.kwargs["env"])

    def test_custom_image(self):
        command = self._command({"MCP_SANDBOX": "docker", "MCP_SANDBOX_IMAGE": "meu/py:1"}).args[0]

        self.assertIn("meu/py:1", command)

    def test_stop_kills_container_by_name(self):
        from unittest import mock

        from central_ia.code_mode import _stop

        process = mock.Mock()
        process.poll.return_value = None
        with (
            mock.patch.dict("os.environ", {"MCP_SANDBOX": "docker"}, clear=True),
            mock.patch("subprocess.run") as run,
        ):
            _stop(process, "code-mode-x")

        self.assertEqual(run.call_args.args[0], ["docker", "kill", "code-mode-x"])


class BridgePromptTests(unittest.TestCase):
    def test_code_mode_prompt_cita_busca_web_do_brave(self):
        from central_ia.code_mode import CODE_MODE_SYSTEM_PROMPT

        self.assertIn(
            "Servidores de nuvem (tavily, exa, firecrawl, context7, zapier, brave) só para pergunta pública:",
            CODE_MODE_SYSTEM_PROMPT,
        )
        self.assertIn(
            "Para pesquisa atual na web, use search_tools para localizar brave_web_search no módulo brave e chame-a por mcp.call.",
            CODE_MODE_SYSTEM_PROMPT,
        )

    def test_prompt_manda_delegar_e_nao_perguntar_pai(self):
        from central_ia.code_mode import CODE_MODE_SYSTEM_PROMPT, HYBRID_SYSTEM_PROMPT

        for prompt in (CODE_MODE_SYSTEM_PROMPT, HYBRID_SYSTEM_PROMPT):
            with self.subTest(prompt=prompt[:30]):
                self.assertIn("delegar", prompt)
                self.assertIn("imagem", prompt)
                self.assertIn("página pai", prompt)
                self.assertIn("Perfil/Quem sou eu.md", prompt)
                self.assertIn("nunca ponha", prompt)


class ReadCacheTests(unittest.TestCase):
    """Cache de leitura por mensagem (laço) e entre mensagens (TTL 120 s)."""

    def _make_tools(self, *, clock=None, write_gate=None, tools=None):
        from central_ia.code_mode import HybridTools, ServerCatalog
        from central_ia.mcp_client import McpServer

        tool_list = tools or [
            {
                "name": "memoria_buscar",
                "description": "Busca",
                "inputSchema": {"type": "object", "properties": {"q": {"type": "string"}}},
            },
            {
                "name": "obsidian_criar",
                "description": "Cria nota",
                "inputSchema": {"type": "object", "properties": {"titulo": {"type": "string"}}},
            },
            _AGORA,
            {
                "name": "pc_print",
                "description": "Print da tela",
                "inputSchema": {"type": "object", "properties": {}},
            },
        ]
        web_tools = [
            {
                "name": "brave_web_search",
                "description": "Web",
                "inputSchema": {"type": "object", "properties": {"q": {"type": "string"}}},
            }
        ]
        transport = FakeMcpTransport(tools=tool_list)

        def routed_transport(url, headers, body, timeout):
            payload = json.loads(body)
            if "api.web.example" in url and payload.get("method") == "tools/list":
                transport.requests.append((url, headers, payload))
                return 200, json.dumps(
                    {"jsonrpc": "2.0", "id": payload["id"], "result": {"tools": web_tools}}
                ).encode()
            return transport(url, headers, body, timeout)

        servers = [
            McpServer("memoria", "http://127.0.0.1:8701/mcp", "Memoria", _SYNTHETIC_KEY),
            McpServer("web", "https://api.web.example/mcp", "Web", _SYNTHETIC_KEY, cloud=True),
        ]
        catalog = ServerCatalog(
            servers,
            transport=routed_transport,
            clock=clock or (lambda: 100.0),
            write_gate=write_gate,
        )
        return HybridTools(catalog), catalog, transport

    def _call_count(self, transport, tool_name=None):
        return sum(
            1
            for _, _, p in transport.requests
            if p["method"] == "tools/call"
            and (tool_name is None or p["params"]["name"] == tool_name)
        )

    def test_same_call_twice_in_message_runs_once_and_warns(self):
        tools, _, transport = self._make_tools()
        tools.begin_message()
        first = tools.run("memoria_buscar", '{"q": "x"}')
        second = tools.run("memoria_buscar", '{"q": "x"}')

        self.assertEqual(self._call_count(transport, "memoria_buscar"), 1)
        self.assertEqual(first, "feito:memoria_buscar")
        self.assertTrue(
            second.startswith("Já consultado neste pedido; não repita: responda com isto.\n")
        )
        self.assertIn(first, second)

    def test_pc_print_repeated_does_not_rerun(self):
        tools, _, transport = self._make_tools()
        tools.begin_message()
        first = tools.run("pc_print", "{}")
        second = tools.run("pc_print", "{}")

        self.assertEqual(self._call_count(transport, "pc_print"), 1)
        self.assertEqual(first, "feito:pc_print")
        self.assertTrue(
            second.startswith("Já consultado neste pedido; não repita: responda com isto.\n")
        )

    def test_repeated_pending_write_does_not_count_as_executed(self):
        from central_ia.write_gate import WriteGate

        gate = WriteGate()
        gate.bind(lambda _msg: 77)
        tools, _, transport = self._make_tools(write_gate=gate)
        tools.begin_message()
        first = tools.run("obsidian_criar", '{"titulo": "Nova"}')
        second = tools.run("obsidian_criar", '{"titulo": "Nova"}')
        self.assertIn("Nada foi gravado ainda", first)
        self.assertTrue(second.startswith("Já consultado neste pedido;"))
        self.assertEqual(self._call_count(transport, "obsidian_criar"), 0)
        self.assertNotIn("obsidian_criar", tools.executed_tools)
        gate.handle_decision(77, True)
        self.assertEqual(self._call_count(transport, "obsidian_criar"), 1)
        self.assertIn("obsidian_criar", tools.executed_tools)

    def test_repeated_unsuccessful_read_does_not_count_as_executed(self):
        tools, catalog, transport = self._make_tools()
        original = catalog._clients["memoria"]._transport

        def failed_read(url, headers, body, timeout):
            status, raw = original(url, headers, body, timeout)
            if json.loads(body).get("method") == "tools/call":
                reply = json.loads(raw)
                reply["result"]["content"][0]["text"] = "Não consegui consultar."
                raw = json.dumps(reply).encode()
            return status, raw

        catalog._clients["memoria"]._transport = failed_read
        tools.begin_message()
        tools.run("memoria_buscar", '{"q": "x"}')
        tools.run("memoria_buscar", '{"q": "x"}')
        self.assertEqual(self._call_count(transport, "memoria_buscar"), 1)
        self.assertNotIn("memoria_buscar", tools.executed_tools)

    def test_cacheable_read_reused_across_messages_within_120s(self):
        now = [100.0]
        tools, _, transport = self._make_tools(clock=lambda: now[0])
        tools.begin_message()
        first = tools.run("memoria_buscar", '{"q": "x"}')
        now[0] = 219.0
        tools.begin_message()
        second = tools.run("memoria_buscar", '{"q": "x"}')

        self.assertEqual(self._call_count(transport, "memoria_buscar"), 1)
        self.assertEqual(first, "feito:memoria_buscar")
        self.assertEqual(second, "feito:memoria_buscar")

    def test_cache_expires_after_120s(self):
        now = [100.0]
        tools, _, transport = self._make_tools(clock=lambda: now[0])
        tools.begin_message()
        tools.run("memoria_buscar", '{"q": "x"}')
        now[0] = 221.0
        tools.begin_message()
        tools.run("memoria_buscar", '{"q": "x"}')

        self.assertEqual(self._call_count(transport, "memoria_buscar"), 2)

    def test_agora_never_cached_across_messages(self):
        now = [100.0]
        tools, _, transport = self._make_tools(clock=lambda: now[0])
        tools.begin_message()
        tools.run("agora", "{}")
        now[0] = 105.0
        tools.begin_message()
        tools.run("agora", "{}")

        self.assertEqual(self._call_count(transport, "agora"), 2)

    def test_write_clears_cache_even_from_another_thread(self):
        from central_ia.write_gate import WriteGate

        now = [100.0]
        gate = WriteGate(clock=lambda: now[0])
        gate.bind(lambda _msg: 77)
        tools, _, transport = self._make_tools(clock=lambda: now[0], write_gate=gate)
        tools.begin_message()
        tools.run("memoria_buscar", '{"q": "x"}')
        tools.run("obsidian_criar", '{"titulo": "Nova"}')
        done = threading.Event()

        def decide():
            gate.handle_decision(77, True)
            done.set()

        t = threading.Thread(target=decide)
        t.start()
        self.assertTrue(done.wait(timeout=2.0))
        t.join(timeout=2.0)

        now[0] = 110.0
        tools.begin_message()
        tools.run("memoria_buscar", '{"q": "x"}')

        self.assertEqual(self._call_count(transport, "memoria_buscar"), 2)

    def test_zerar_clears_cache(self):
        now = [100.0]
        tools, _, transport = self._make_tools(clock=lambda: now[0])
        tools.begin_message()
        tools.run("memoria_buscar", '{"q": "x"}')
        tools.clear_session_privacy()
        now[0] = 105.0
        tools.begin_message()
        tools.run("memoria_buscar", '{"q": "x"}')

        self.assertEqual(self._call_count(transport, "memoria_buscar"), 2)

    def test_confirmed_write_invalidates_reads_in_current_message(self):
        from central_ia.write_gate import WriteGate

        gate = WriteGate()
        gate.bind(lambda _msg: 77)
        tools, _, transport = self._make_tools(write_gate=gate)
        tools.begin_message()
        tools.run("memoria_buscar", '{"q": "x"}')
        tools.run("obsidian_criar", '{"titulo": "Nova"}')
        gate.handle_decision(77, True)
        result = tools.run("memoria_buscar", '{"q": "x"}')
        self.assertEqual(result, "feito:memoria_buscar")
        self.assertEqual(self._call_count(transport, "memoria_buscar"), 2)
        tools.run("obsidian_criar", '{"titulo": "Nova"}')
        self.assertIsNone(gate.handle_decision(77, True))
        self.assertEqual(self._call_count(transport, "obsidian_criar"), 1)

    def test_read_in_flight_cannot_repopulate_invalidated_cache(self):
        from central_ia.code_mode import _RunState, _guarded_call
        from central_ia.write_gate import WriteGate

        gate = WriteGate()
        gate.bind(lambda _msg: 77)
        tools, catalog, transport = self._make_tools(write_gate=gate)
        original = catalog._clients["memoria"]._transport
        started, resume = threading.Event(), threading.Event()

        def slow_read(url, headers, body, timeout):
            response = original(url, headers, body, timeout)
            payload = json.loads(body)
            if payload.get("params", {}).get("name") == "memoria_buscar":
                started.set()
                if not resume.wait(2):
                    raise AssertionError("leitura não liberada")
            return response

        catalog._clients["memoria"]._transport = slow_read
        tools.begin_message()
        tools.run("obsidian_criar", '{"titulo": "Nova"}')
        results = []
        reader = threading.Thread(
            target=lambda: results.append(
                _guarded_call(catalog, "memoria", "memoria_buscar", {"q": "x"}, _RunState())
            )
        )
        reader.start()
        try:
            self.assertTrue(started.wait(2))
            gate.handle_decision(77, True)
        finally:
            resume.set()
            reader.join(2)
        self.assertEqual(results, ["feito:memoria_buscar"])
        tools.begin_message()
        tools.run("memoria_buscar", '{"q": "x"}')
        self.assertEqual(self._call_count(transport, "memoria_buscar"), 2)

    def test_write_invalidates_non_whitelisted_read_in_current_message(self):
        from central_ia.write_gate import WriteGate

        gate = WriteGate()
        gate.bind(lambda _msg: 77)
        tools, _, transport = self._make_tools(
            write_gate=gate,
            tools=[
                {"name": "obsidian_ler", "inputSchema": {"type": "object"}},
                {"name": "obsidian_criar", "inputSchema": {"type": "object"}},
            ],
        )
        tools.begin_message()
        tools.run("obsidian_ler", '{"nota": "Nova"}')
        tools.run("obsidian_criar", '{"titulo": "Nova"}')
        gate.handle_decision(77, True)
        self.assertEqual(tools.run("obsidian_ler", '{"nota": "Nova"}'), "feito:obsidian_ler")
        self.assertEqual(self._call_count(transport, "obsidian_ler"), 2)

    def test_cached_read_marks_private_and_blocks_public_web(self):
        from central_ia.code_mode import CallRefused, _guarded_call

        now = [100.0]
        tools, catalog, _ = self._make_tools(clock=lambda: now[0])
        tools.begin_message()
        tools.run("memoria_buscar", '{"q": "x"}')

        now[0] = 110.0
        tools.begin_message()
        _guarded_call(catalog, "memoria", "memoria_buscar", {"q": "x"}, tools._state)
        self.assertTrue(tools.read_private)
        with self.assertRaises(CallRefused):
            _guarded_call(catalog, "web", "brave_web_search", {"q": "y"}, tools._state)

    def test_cached_read_counts_as_executed(self):
        now = [100.0]
        tools, _, _ = self._make_tools(clock=lambda: now[0])
        tools.begin_message()
        tools.run("memoria_buscar", '{"q": "x"}')

        now[0] = 110.0
        tools.begin_message()
        self.assertNotIn("memoria_buscar", tools.executed_tools)
        tools.run("memoria_buscar", '{"q": "x"}')
        self.assertIn("memoria_buscar", tools.executed_tools)

    def test_cache_respects_64_entries_and_200kb(self):
        from central_ia.code_mode import ReadCache

        cache = ReadCache()
        for i in range(65):
            cache.put(f"k{i}", f"v{i}", 100.0)
        self.assertIsNone(cache.get("k0", 101.0))
        self.assertEqual(cache.get("k1", 101.0), "v1")
        self.assertEqual(cache.get("k64", 101.0), "v64")

        cache.put("huge", "x" * (200 * 1024 + 1), 101.0)
        self.assertIsNone(cache.get("huge", 102.0))
        self.assertEqual(cache.get("k1", 102.0), "v1")

    def test_cache_hit_logs_resultado_cache_without_arguments(self):
        now = [100.0]
        tools, _, _ = self._make_tools(clock=lambda: now[0])
        tools.begin_message()
        tools.run("memoria_buscar", '{"q": "segredo-busca"}')

        now[0] = 110.0
        tools.begin_message()
        with self.assertLogs("central_ia.code_mode", level="INFO") as logs:
            tools.run("memoria_buscar", '{"q": "segredo-busca"}')

        joined = "\n".join(logs.output)
        self.assertIn("resultado=cache", joined)
        self.assertIn("ms=0", joined)
        self.assertNotIn("segredo-busca", joined)

    def test_pc_abrir_repetition_keeps_one_card_and_one_execution(self):
        from central_ia.write_gate import WriteGate

        gate = WriteGate()
        cards = []
        gate.bind(lambda text: cards.append(text) or 77)
        tools, _, transport = self._make_tools(
            write_gate=gate,
            tools=[{"name": "pc_abrir", "inputSchema": {"type": "object"}}],
        )
        tools.begin_message()
        tools.run("pc_abrir", '{"alvo": "app:teste"}')
        repeated = tools.run("pc_abrir", '{"alvo": "app:teste"}')
        self.assertEqual(len(cards), 1)
        self.assertTrue(repeated.startswith("Já consultado neste pedido;"))
        self.assertNotIn("pc_abrir", tools.executed_tools)
        gate.handle_decision(77, True)
        tools.run("pc_abrir", '{"alvo": "app:teste"}')
        self.assertEqual(len(cards), 1)
        self.assertEqual(self._call_count(transport, "pc_abrir"), 1)
        tools.begin_message()
        tools.run("pc_abrir", '{"alvo": "app:teste"}')
        self.assertEqual(len(cards), 2)

    def test_only_whitelisted_reads_are_reused_between_messages(self):
        from central_ia.code_mode import CACHEABLE_READS, PUBLIC_WEB_TOOLS
        from central_ia.write_gate import is_write_tool

        for name in CACHEABLE_READS | PUBLIC_WEB_TOOLS | {"pc_print", "agora", "e2_status"}:
            with self.subTest(tool=name):
                self.assertFalse(is_write_tool(name))
                tools, _, transport = self._make_tools(
                    tools=[{"name": name, "inputSchema": {"type": "object"}}]
                )
                tools.begin_message()
                tools.run(name, "{}")
                tools.begin_message()
                tools.run(name, "{}")
                self.assertEqual(
                    self._call_count(transport, name), 1 if name in CACHEABLE_READS else 2
                )

    def test_public_cached_result_preserves_external_mark(self):
        from central_ia.code_mode import _RunState, _guarded_call

        tools, catalog, transport = self._make_tools(
            tools=[{"name": "web_ler", "inputSchema": {"type": "object"}}]
        )
        state = _RunState()
        first = _guarded_call(catalog, "memoria", "web_ler", {"url": "https://example.com"}, state)
        state.read_external = False
        second = _guarded_call(catalog, "memoria", "web_ler", {"url": "https://example.com"}, state)
        self.assertTrue(state.read_external)
        self.assertEqual(
            second, "Já consultado neste pedido; não repita: responda com isto.\n" + first
        )
        self.assertEqual(self._call_count(transport, "web_ler"), 1)
        self.assertFalse(tools.read_private)

    def test_cache_evicts_fifo_at_combined_size_limit(self):
        from central_ia.code_mode import ReadCache

        cache = ReadCache()
        cache.put("a", "á" * (100 * 1024), 0)
        cache.put("b", "b" * (100 * 1024), 0)
        self.assertIsNotNone(cache.get("a", 1))
        cache.put("c", "c", 1)
        self.assertIsNone(cache.get("a", 1))
        self.assertIsNotNone(cache.get("b", 1))
        self.assertEqual(cache.get("c", 1), "c")

    def test_ttl_expires_at_exactly_120_seconds(self):
        from central_ia.code_mode import ReadCache

        cache = ReadCache()
        cache.put("a", "value", 100)
        self.assertEqual(cache.get("a", 219.999), "value")
        self.assertIsNone(cache.get("a", 220))

    def test_sorted_arguments_reuse_same_result(self):
        tools, _, transport = self._make_tools(
            tools=[{"name": "memoria_buscar", "inputSchema": {"type": "object"}}]
        )
        tools.begin_message()
        first = tools.run("memoria_buscar", '{"q": "x", "limite": 2}')
        tools.begin_message()
        self.assertEqual(tools.run("memoria_buscar", '{"limite": 2, "q": "x"}'), first)
        self.assertEqual(self._call_count(transport, "memoria_buscar"), 1)


if __name__ == "__main__":
    unittest.main()
