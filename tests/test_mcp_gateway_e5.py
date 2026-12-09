"""Gateways e5: autenticação, allowlist, reserva persistente e falha fechada."""

import http.client
import json
import secrets
import threading
from concurrent.futures import ThreadPoolExecutor

import pytest

from central_ia.mcp_client import McpHttpClient, McpServer
from central_ia.mcp_http_server import create_server
from scripts.mcp_gateway_e5 import gateway_tools, monthly_budget


class Backend:
    def __init__(self):
        self.tools = [
            {"name": name, "description": "synthetic", "inputSchema": {"type": "object"}}
            for name in (
                "brave_web_search",
                "brave_summarizer",
                "headroom_compress",
                "headroom_retrieve",
                "headroom_stats",
            )
        ]
        self.calls = []
        self.fail = False

    def call(self, name, arguments):
        self.calls.append((name, arguments))
        if self.fail:
            raise RuntimeError("private upstream detail")
        return "synthetic response"


def test_bearer_required_before_upstream_or_budget(tmp_path):
    backend = Backend()
    tools = gateway_tools("brave", backend, monthly_budget(tmp_path / "budget.json", 1, 5000))
    token = secrets.token_hex(32)
    server = create_server("127.0.0.1", 0, token, tools)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        for auth in (None, "Bearer wrong"):
            connection = http.client.HTTPConnection(*server.server_address, timeout=3)
            headers = {} if auth is None else {"Authorization": auth}
            connection.request(
                "POST",
                "/mcp",
                json.dumps(
                    {
                        "jsonrpc": "2.0",
                        "id": 1,
                        "method": "tools/call",
                        "params": {"name": "brave_web_search"},
                    }
                ),
                headers,
            )
            response = connection.getresponse()
            assert response.status == 401
            response.read()
            connection.close()
        assert not backend.calls
        assert not (tmp_path / "budget.json").exists()
        client = McpHttpClient(
            McpServer("brave", f"http://127.0.0.1:{server.server_port}/mcp", "", token)
        )
        assert [t["name"] for t in client.list_tools()] == ["brave_web_search"]
        assert client.call_tool("brave_web_search", {"query": "public"}) == "synthetic response"
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


def test_budget_survives_restart_and_blocks_before_upstream(tmp_path):
    path = tmp_path / "budget.json"
    backend = Backend()
    for _ in range(2):  # US$ 0,01 / US$ 0,005 = duas chamadas.
        tool = gateway_tools("brave", backend, monthly_budget(path, 1, 5000))["brave_web_search"]
        assert tool.handler({"query": "public"}) == "synthetic response"
    tool = gateway_tools("brave", backend, monthly_budget(path, 1, 5000))["brave_web_search"]
    with pytest.raises(ValueError, match="cota"):
        tool.handler({"query": "public"})
    assert len(backend.calls) == 2
    path.write_text("broken", encoding="utf-8")
    with pytest.raises(ValueError):
        tool.handler({"query": "public"})
    assert len(backend.calls) == 2


def test_failed_call_is_charged_once_and_sanitized(tmp_path, caplog):
    backend = Backend()
    backend.fail = True
    path = tmp_path / "budget.json"
    budget = monthly_budget(path, 1, 5000)
    tool = gateway_tools("brave", backend, budget)["brave_web_search"]
    with pytest.raises(ValueError, match="gateway") as error:
        tool.handler({"query": "public"})
    assert "private" not in str(error.value) + caplog.text
    assert len(backend.calls) == 1
    assert budget.remaining("brave") == 1


def test_headroom_has_only_three_tools_and_no_budget():
    backend = Backend()
    tools = gateway_tools("headroom", backend)
    assert set(tools) == {"headroom_compress", "headroom_retrieve", "headroom_stats"}
    assert tools["headroom_stats"].handler({}) == "synthetic response"


@pytest.mark.parametrize("cents,cost", [(0, 5000), (-1, 5000), (1, 0), (True, 5000)])
def test_invalid_budget_refuses_start(tmp_path, cents, cost):
    with pytest.raises(ValueError):
        monthly_budget(tmp_path / "budget.json", cents, cost)


def test_concurrent_calls_cannot_exceed_budget(tmp_path):
    backend = Backend()
    tool = gateway_tools("brave", backend, monthly_budget(tmp_path / "budget.json", 1, 5000))[
        "brave_web_search"
    ]

    def call(_):
        try:
            tool.handler({"query": "public"})
            return True
        except ValueError:
            return False

    with ThreadPoolExecutor(max_workers=8) as pool:
        assert sum(pool.map(call, range(8))) == 2
    assert len(backend.calls) == 2
