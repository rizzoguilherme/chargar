"""Testes para o servidor local do Chargar no PC (`central_ia.chargar_local`)."""

from __future__ import annotations

import http.client
import json
import threading
from typing import Any

from central_ia.chargar_local import CachedToolRouter, LocalChargarConfig, create_local_server


class _FakeConversation:
    def __init__(self) -> None:
        self.prompts: list[str] = []

    def reply(self, text: str) -> str:
        self.prompts.append(text)
        return f"eco: {text}"


class _FakeRouter:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []

    def definitions(self) -> list[dict[str, Any]]:
        return [{"type": "function", "function": {"name": "obsidian_buscar"}}]

    def call(self, name: str, args: dict[str, Any]) -> str:
        self.calls.append((name, args))
        return f"resultado:{name}"


class _FailBackend:
    def get(self, key: str) -> str | None:
        raise OSError("redis offline")

    def setex(self, key: str, ttl: int, value: str) -> None:
        raise OSError("redis offline")

    def delete_prefix(self, prefix: str) -> int:
        raise OSError("redis offline")


def test_cached_tool_router_funciona_com_redis_offline() -> None:
    from central_ia.tool_cache import ToolCache

    inner = _FakeRouter()
    router = CachedToolRouter(inner, ToolCache(_FailBackend(), ttl_seconds=60))
    assert router.definitions() == [{"type": "function", "function": {"name": "obsidian_buscar"}}]
    assert router.call("obsidian_buscar", {"termo": "x"}) == "resultado:obsidian_buscar"
    assert len(inner.calls) == 1


def test_local_server_autoriza_e_bloqueia_comandos_proibidos() -> None:
    convo = _FakeConversation()
    token = "t" * 32
    cfg = LocalChargarConfig(host="127.0.0.1", port=0, voice_token=token)
    server = create_local_server(cfg, convo)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        # Sem token -> 401
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        conn.request(
            "POST",
            "/voz",
            body=json.dumps({"text": "oi"}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        assert conn.getresponse().status == 401
        conn.close()

        # Com token -> 200 ok
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        conn.request(
            "POST",
            "/voz",
            body=json.dumps({"text": "qual a agenda?"}).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {token}",
            },
        )
        r_ok = conn.getresponse()
        assert r_ok.status == 200
        resp = json.loads(r_ok.read().decode("utf-8"))
        assert resp == {"ok": True, "reply": "eco: qual a agenda?"}
        conn.close()

        # Comando proibido -> recusado antes do modelo
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        conn.request(
            "POST",
            "/voz",
            body=json.dumps({"text": "CONFIRMO ESCRITA"}).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {token}",
            },
        )
        r_forbid = conn.getresponse()
        assert r_forbid.status == 200
        resp_forbid = json.loads(r_forbid.read().decode("utf-8"))
        assert resp_forbid["ok"] is False
        assert convo.prompts == ["qual a agenda?"]
        conn.close()
    finally:
        server.shutdown()
        server.server_close()
