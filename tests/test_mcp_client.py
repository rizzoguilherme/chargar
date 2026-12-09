"""Testes do cliente MCP v2: sessão, SSE, cabeçalho configurável e erros sem corpo.

Sem rede: o transporte é um dublê que imita um servidor com sessão (`Mcp-Session-Id`).
"""

import json
import unittest

from central_ia.mcp_client import McpError, McpHttpClient, McpServer

_SYNTHETIC_KEY = "token-sintetico-0123456789abcdef0123"
_TOOL = {"name": "buscar", "description": "Busca", "inputSchema": {"type": "object"}}


class FakeSessionServer:
    """Servidor MCP falso: exige `initialize`, devolve sessão e responde em JSON ou SSE."""

    def __init__(self, *, sse=False, session="sessao-abc", expire_once=False):
        self.sse = sse
        self.session = session
        self.expire_once = expire_once
        self.requests = []  # (headers, payload)

    def __call__(self, url, headers, body, timeout):
        payload = json.loads(body)
        self.requests.append((headers, payload))
        method = payload["method"]
        sent = headers.get("Mcp-Session-Id")
        if method == "initialize":
            return self._reply(payload, {"protocolVersion": "2025-03-26", "capabilities": {}}, True)
        if self.session and method != "initialize" and sent != self.session:
            return 404, b"corpo-secreto-do-servidor", {}
        if self.expire_once and method.startswith("tools/"):
            self.expire_once = False
            self.session = "sessao-nova"
            return 404, b"corpo-secreto-do-servidor", {}
        if "id" not in payload:
            return 202, b"", {}
        if method == "tools/list":
            return self._reply(payload, {"tools": [_TOOL]}, False)
        return self._reply(payload, {"content": [{"type": "text", "text": "ok"}]}, False)

    def _reply(self, payload, result, with_session):
        message = json.dumps({"jsonrpc": "2.0", "id": payload["id"], "result": result})
        headers = {"mcp-session-id": self.session} if with_session and self.session else {}
        if self.sse:
            ping = 'event: message\ndata: {"jsonrpc":"2.0","method":"notifications/ping"}\n\n'
            return 200, f"{ping}event: message\ndata: {message}\n\n".encode(), headers
        return 200, message.encode(), headers

    def methods(self):
        return [p["method"] for _, p in self.requests]


def _client(server, **changes):
    fields = {"name": "web", "url": "https://mcp.exemplo.invalido/mcp", "description": "Web"}
    fields.update(changes)
    return McpHttpClient(McpServer(token=_SYNTHETIC_KEY, **fields), transport=server)


class McpClientV2Tests(unittest.TestCase):
    def test_sse_resposta_lida(self):
        client = _client(FakeSessionServer(sse=True))

        self.assertEqual([t["name"] for t in client.list_tools()], ["buscar"])
        self.assertEqual(client.call_tool("buscar", {}), "ok")

    def test_session_id_reenviado(self):
        server = FakeSessionServer()
        client = _client(server)

        client.list_tools()
        client.call_tool("buscar", {})

        later = [h for h, p in server.requests if p["method"] != "initialize"]
        self.assertTrue(later)
        self.assertTrue(all(h.get("Mcp-Session-Id") == "sessao-abc" for h in later))

    def test_header_x_api_key_sem_scheme(self):
        server = FakeSessionServer(session="")
        client = _client(server, header="x-api-key", scheme="")

        client.list_tools()

        for headers, _ in server.requests:
            self.assertEqual(headers["x-api-key"], _SYNTHETIC_KEY)
            self.assertNotIn("Authorization", headers)
            self.assertIn("text/event-stream", headers["Accept"])

    def test_bearer_continua_o_padrao(self):
        server = FakeSessionServer()
        _client(server).list_tools()

        self.assertEqual(server.requests[0][0]["Authorization"], f"Bearer {_SYNTHETIC_KEY}")

    def test_initialize_uma_vez(self):
        server = FakeSessionServer()
        client = _client(server)

        client.list_tools()
        client.call_tool("buscar", {})
        client.call_tool("buscar", {})

        self.assertEqual(server.methods().count("initialize"), 1)
        self.assertEqual(server.methods().count("notifications/initialized"), 1)
        self.assertEqual(server.methods()[:2], ["initialize", "notifications/initialized"])

    def test_sessao_expirada_reinicia_uma_vez(self):
        server = FakeSessionServer(expire_once=True)
        client = _client(server)

        self.assertEqual([t["name"] for t in client.list_tools()], ["buscar"])
        self.assertEqual(server.methods().count("initialize"), 2)

    def test_sessao_que_continua_falhando_nao_entra_em_laco(self):
        def always_404(url, headers, body, timeout):
            payload = json.loads(body)
            if payload["method"] == "initialize":
                message = {"jsonrpc": "2.0", "id": payload["id"], "result": {}}
                return 200, json.dumps(message).encode(), {"mcp-session-id": "s"}
            if "id" not in payload:
                return 202, b"", {}
            return 404, b"", {}

        client = McpHttpClient(
            McpServer("web", "https://x.invalido/mcp", "Web", _SYNTHETIC_KEY), transport=always_404
        )

        with self.assertRaises(McpError):
            client.list_tools()

    def test_erro_sem_corpo_da_resposta(self):
        def refuse(url, headers, body, timeout):
            return 500, b"corpo-secreto-do-servidor", {}

        client = McpHttpClient(
            McpServer("web", "https://x.invalido/mcp", "Web", _SYNTHETIC_KEY), transport=refuse
        )

        with self.assertRaises(McpError) as caught:
            client.list_tools()
        self.assertNotIn("corpo-secreto", str(caught.exception))
        self.assertIn("HTTP 500", str(caught.exception))

    def test_erro_de_sessao_sem_corpo_da_resposta(self):
        server = FakeSessionServer()
        server.session = "outra"  # o servidor nunca aceita a sessão enviada

        def stubborn(url, headers, body, timeout):
            status, raw, extra = server(url, headers, body, timeout)
            return status, raw, ({"mcp-session-id": "sessao-abc"} if extra else extra)

        client = McpHttpClient(
            McpServer("web", "https://x.invalido/mcp", "Web", _SYNTHETIC_KEY), transport=stubborn
        )

        with self.assertRaises(McpError) as caught:
            client.list_tools()
        self.assertNotIn("corpo-secreto", str(caught.exception))

    def test_token_nao_aparece_em_repr_nem_erro(self):
        server = McpServer("web", "https://x.invalido/mcp", "Web", _SYNTHETIC_KEY)

        def refuse(url, headers, body, timeout):
            return 401, _SYNTHETIC_KEY.encode(), {}

        with self.assertRaises(McpError) as caught:
            McpHttpClient(server, transport=refuse).list_tools()

        self.assertNotIn(_SYNTHETIC_KEY, repr(server))
        self.assertNotIn(_SYNTHETIC_KEY, str(caught.exception))

    def test_transporte_antigo_de_duas_posicoes_continua_valendo(self):
        def legacy(url, headers, body, timeout):
            payload = json.loads(body)
            if "id" not in payload:
                return 202, b""
            result = {"tools": [_TOOL]} if payload["method"] == "tools/list" else {}
            return 200, json.dumps({"id": payload["id"], "result": result}).encode()

        client = McpHttpClient(
            McpServer("casa", "http://127.0.0.1:1/mcp", "Casa", _SYNTHETIC_KEY), transport=legacy
        )

        self.assertEqual(len(client.list_tools()), 1)


class SseParsingTests(unittest.TestCase):
    def _list_via(self, sse_body: bytes):
        def transport(url, headers, body, timeout):
            payload = json.loads(body)
            if "id" not in payload:
                return 202, b""
            if payload["method"] == "initialize":
                return 200, json.dumps({"id": payload["id"], "result": {}}).encode()
            return 200, sse_body.replace(b"__ID__", str(payload["id"]).encode())

        client = McpHttpClient(
            McpServer("web", "https://x.invalido/mcp", "Web", _SYNTHETIC_KEY), transport=transport
        )
        return client.list_tools()

    def test_sse_data_multilinha(self):
        body = (
            b"event: message\n"
            b'data: {"jsonrpc":"2.0","id":__ID__,\n'
            b'data: "result":{"tools":[{"name":"buscar"}]}}\n\n'
        )

        self.assertEqual([t["name"] for t in self._list_via(body)], ["buscar"])

    def test_sse_com_crlf(self):
        body = (
            b"event: message\r\n"
            b'data: {"jsonrpc":"2.0","method":"notifications/ping"}\r\n\r\n'
            b"event: message\r\n"
            b'data: {"jsonrpc":"2.0","id":__ID__,"result":{"tools":[{"name":"buscar"}]}}\r\n\r\n'
        )

        self.assertEqual([t["name"] for t in self._list_via(body)], ["buscar"])

    def test_sse_sem_resposta_do_id_e_erro(self):
        body = b'data: {"jsonrpc":"2.0","id":9999,"result":{"tools":[]}}\n\n'

        with self.assertRaises(McpError):
            self._list_via(body)


class ConcurrencyTests(unittest.TestCase):
    def test_initialize_unico_com_threads_simultaneas(self):
        import threading
        import time

        server = FakeSessionServer()
        lock = threading.Lock()

        def slow(url, headers, body, timeout):
            if json.loads(body)["method"] == "initialize":
                time.sleep(0.05)  # abre a janela para o segundo initialize
            with lock:
                return server(url, headers, body, timeout)

        client = McpHttpClient(
            McpServer("web", "https://x.invalido/mcp", "Web", _SYNTHETIC_KEY), transport=slow
        )
        errors = []

        def work():
            try:
                client.list_tools()
            except McpError as error:
                errors.append(error)

        threads = [threading.Thread(target=work) for _ in range(8)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()

        self.assertEqual(errors, [])
        self.assertEqual(server.methods().count("initialize"), 1)


class TimeoutTests(unittest.TestCase):
    def test_timeouts_separados_para_listar_e_chamar(self):
        seen = []

        def transport(url, headers, body, timeout):
            payload = json.loads(body)
            seen.append((payload["method"], timeout))
            if "id" not in payload:
                return 202, b""
            result = {"tools": [_TOOL]} if payload["method"] == "tools/list" else {"content": []}
            return 200, json.dumps({"id": payload["id"], "result": result}).encode()

        client = McpHttpClient(
            McpServer("web", "https://x.invalido/mcp", "Web", _SYNTHETIC_KEY),
            transport=transport,
            timeout=5.0,
            call_timeout=45.0,
        )

        client.list_tools()
        client.call_tool("buscar", {})

        by_method = dict(seen)
        self.assertEqual(by_method["initialize"], 5.0)
        self.assertEqual(by_method["tools/list"], 5.0)
        self.assertEqual(by_method["tools/call"], 45.0)

    def test_sem_resposta_e_erro_de_leitura_e_conexao_recusada_nao(self):
        import socket

        from central_ia.mcp_client import McpReadError

        with socket.socket() as silent:  # aceita a conexão (backlog) e nunca responde
            silent.bind(("127.0.0.1", 0))
            silent.listen(1)
            url = f"http://127.0.0.1:{silent.getsockname()[1]}/mcp"
            client = McpHttpClient(McpServer("web", url, "Web", _SYNTHETIC_KEY), timeout=0.3)
            with self.assertRaises(McpReadError):
                client.list_tools()
        with socket.socket() as closed:
            closed.bind(("127.0.0.1", 0))
            url = f"http://127.0.0.1:{closed.getsockname()[1]}/mcp"
        client = McpHttpClient(McpServer("web", url, "Web", _SYNTHETIC_KEY), timeout=0.3)
        with self.assertRaises(McpError) as caught:
            client.list_tools()
        self.assertNotIsInstance(caught.exception, McpReadError)


if __name__ == "__main__":
    unittest.main()
