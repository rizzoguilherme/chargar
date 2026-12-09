"""Testes para o cache Redis de ferramentas (`central_ia.tool_cache`)."""

from __future__ import annotations

from typing import Any

from central_ia.tool_cache import ToolCache


class _FakeBackend:
    """Backend em memória simulando operações básicas de chave/prefixo do Redis."""

    def __init__(self, *, fail: bool = False) -> None:
        self.store: dict[str, str] = {}
        self.fail = fail
        self.ttls: list[int] = []

    def get(self, key: str) -> str | None:
        if self.fail:
            raise OSError("redis indisponível")
        return self.store.get(key)

    def setex(self, key: str, ttl: int, value: str) -> None:
        if self.fail:
            raise TimeoutError("redis timeout")
        self.ttls.append(ttl)
        self.store[key] = value

    def delete_prefix(self, prefix: str) -> int:
        if self.fail:
            raise OSError("redis indisponível")
        keys = [k for k in self.store if k.startswith(prefix)]
        for k in keys:
            del self.store[k]
        return len(keys)


def test_cache_hit_em_leitura_nao_repete_chamada() -> None:
    backend = _FakeBackend()
    cache = ToolCache(backend, ttl_seconds=120)
    calls: list[tuple[str, dict[str, Any]]] = []

    def _fn(name: str, args: dict[str, Any]) -> str:
        calls.append((name, args))
        return "nota-central-ia"

    r1 = cache.call("obsidian_buscar", {"termo": "central"}, _fn)
    r2 = cache.call("obsidian_buscar", {"termo": "central"}, _fn)
    assert r1 == "nota-central-ia"
    assert r2 == "nota-central-ia"
    assert len(calls) == 1
    assert backend.ttls == [120]


def test_escrita_invalida_leituras_do_mesmo_dominio() -> None:
    backend = _FakeBackend()
    cache = ToolCache(backend, ttl_seconds=120)
    calls = 0

    def _fn(name: str, args: dict[str, Any]) -> str:
        nonlocal calls
        calls += 1
        return f"res-{calls}"

    assert cache.call("obsidian_buscar", {"termo": "a"}, _fn) == "res-1"
    assert cache.call("notion_buscar", {"termo": "b"}, _fn) == "res-2"
    cache.call("obsidian_atualizar", {"caminho": "a.md", "conteudo": "x"}, _fn)
    # obsidian foi invalidado -> chama _fn novamente (res-4)
    assert cache.call("obsidian_buscar", {"termo": "a"}, _fn) == "res-4"
    # notion permaneceu em cache -> ainda retorna res-2
    assert cache.call("notion_buscar", {"termo": "b"}, _fn) == "res-2"


def test_falha_no_redis_faz_degradacao_graciosa() -> None:
    backend = _FakeBackend(fail=True)
    cache = ToolCache(backend, ttl_seconds=60)
    calls = 0

    def _fn(name: str, args: dict[str, Any]) -> str:
        nonlocal calls
        calls += 1
        return "ok-sem-cache"

    assert cache.call("tuya_listar", {}, _fn) == "ok-sem-cache"
    assert cache.call("tuya_listar", {}, _fn) == "ok-sem-cache"
    assert calls == 2


def test_erro_nao_e_cacheado() -> None:
    backend = _FakeBackend()
    cache = ToolCache(backend, ttl_seconds=60)
    calls = 0

    def _fn(name: str, args: dict[str, Any]) -> str:
        nonlocal calls
        calls += 1
        return "Erro: falha temporária" if calls == 1 else "sucesso"

    assert cache.call("planilha_ler", {}, _fn).startswith("Erro:")
    assert cache.call("planilha_ler", {}, _fn) == "sucesso"
    assert calls == 2
