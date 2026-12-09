"""Cache curto de ferramentas em Redis (via protocolo RESP mínimo) com invalidação em escrita.

Projetado para leituras repetidas no Chargar Local do PC (Notion, Obsidian, Tuya, arquivos,
planilhas) sem adicionar dependências externas obrigatórias e com degradação graciosa: se o
Redis estiver inacessível, as chamadas seguem direto para a ferramenta original.
"""

from __future__ import annotations

import hashlib
import json
import logging
import socket
from collections.abc import Callable
from typing import Any, Protocol

_LOGGER = logging.getLogger(__name__)
_DEFAULT_TTL_SECONDS = 120
_DEFAULT_TIMEOUT = 0.3

# Mapeamento ferramenta -> (domínio, é_escrita) para cache seletivo e invalidação por prefixo.
_DOMAIN_RULES: tuple[tuple[str, str, bool], ...] = (
    ("obsidian_atualizar", "obsidian", True),
    ("obsidian_criar", "obsidian", True),
    ("obsidian_apagar", "obsidian", True),
    ("obsidian_", "obsidian", False),
    ("notion_atualizar", "notion", True),
    ("notion_criar", "notion", True),
    ("notion_", "notion", False),
    ("tuya_controlar", "tuya", True),
    ("tuya_cena", "tuya", True),
    ("tuya_", "tuya", False),
    ("arquivo_atualizar", "pc", True),
    ("arquivos_mover", "pc", True),
    ("arquivos_copiar", "pc", True),
    ("arquivos_renomear", "pc", True),
    ("arquivos_apagar", "pc", True),
    ("pc_buscar", "pc", False),
    ("arquivos_listar", "pc", False),
    ("arquivos_ler", "pc", False),
    ("planilha_atualizar", "planilha", True),
    ("planilha_ler", "planilha", False),
)


class CacheBackend(Protocol):
    """Contrato mínimo de backend chave-valor compatível com Redis."""

    def get(self, key: str) -> str | None:
        """Retorna o valor em texto ou ``None`` se ausente."""

    def setex(self, key: str, ttl: int, value: str) -> None:
        """Grava ``value`` em ``key`` com expiração em ``ttl`` segundos."""

    def delete_prefix(self, prefix: str) -> int:
        """Remove todas as chaves iniciadas por ``prefix`` e retorna a contagem."""


class RespRedisBackend:
    """Cliente RESP2 mínimo sobre socket TCP (stdlib) para Redis em ``127.0.0.1:6379``."""

    def __init__(
        self,
        host: str = "127.0.0.1",
        port: int = 6379,
        timeout: float = _DEFAULT_TIMEOUT,
    ) -> None:
        self._host = host
        self._port = port
        self._timeout = timeout

    def _command(self, *parts: str) -> Any:
        payload = bytearray(f"*{len(parts)}\r\n".encode("ascii"))
        for part in parts:
            raw = part.encode("utf-8")
            payload.extend(f"${len(raw)}\r\n".encode("ascii"))
            payload.extend(raw)
            payload.extend(b"\r\n")
        with socket.create_connection((self._host, self._port), timeout=self._timeout) as sock:
            sock.settimeout(self._timeout)
            sock.sendall(bytes(payload))
            reader = sock.makefile("rb")
            return _read_resp(reader)

    def get(self, key: str) -> str | None:
        """Obtém uma chave do Redis."""
        value = self._command("GET", key)
        return value if isinstance(value, str) else None

    def setex(self, key: str, ttl: int, value: str) -> None:
        """Grava uma chave com TTL em segundos."""
        self._command("SETEX", key, str(ttl), value)

    def delete_prefix(self, prefix: str) -> int:
        """Varre com ``SCAN`` e remove chaves que começam com ``prefix``."""
        cursor = "0"
        removed = 0
        pattern = f"{prefix}*"
        while True:
            reply = self._command("SCAN", cursor, "MATCH", pattern, "COUNT", "100")
            if not isinstance(reply, list) or len(reply) != 2:
                break
            next_cursor, keys = reply
            if isinstance(keys, list) and keys:
                str_keys = [str(k) for k in keys]
                count = self._command("DEL", *str_keys)
                if isinstance(count, int):
                    removed += count
            cursor = str(next_cursor or "0")
            if cursor == "0":
                break
        return removed


def _read_resp(reader: Any) -> Any:
    line = reader.readline()
    if not line:
        raise OSError("conexão Redis encerrada inesperadamente")
    prefix = line[:1]
    body = line[1:].rstrip(b"\r\n")
    if prefix == b"+":
        return body.decode("utf-8", errors="replace")
    if prefix == b"-":
        raise OSError(body.decode("utf-8", errors="replace"))
    if prefix == b":":
        return int(body)
    if prefix == b"$":
        size = int(body)
        if size < 0:
            return None
        data = reader.read(size)
        reader.read(2)  # CRLF
        return data.decode("utf-8", errors="replace")
    if prefix == b"*":
        count = int(body)
        if count < 0:
            return None
        return [_read_resp(reader) for _ in range(count)]
    raise OSError("resposta RESP inválida")


def _classify(name: str) -> tuple[str, bool] | None:
    for prefix, domain, is_write in _DOMAIN_RULES:
        if name.startswith(prefix):
            return domain, is_write
    return None


def _cache_key(domain: str, name: str, args: dict[str, Any]) -> str:
    canonical = json.dumps(args, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    digest = hashlib.sha256(f"{name}:{canonical}".encode("utf-8")).hexdigest()[:24]
    return f"central_ia:tool:{domain}:{name}:{digest}"


class ToolCache:
    """Envolve chamadas de ferramentas com cache em Redis e invalidação por domínio."""

    def __init__(
        self,
        backend: CacheBackend | None = None,
        ttl_seconds: int = _DEFAULT_TTL_SECONDS,
    ) -> None:
        if ttl_seconds <= 0:
            raise ValueError("ttl_seconds deve ser positivo")
        self._backend = backend if backend is not None else RespRedisBackend()
        self._ttl = ttl_seconds

    def call(
        self,
        name: str,
        args: dict[str, Any],
        fn: Callable[[str, dict[str, Any]], str],
    ) -> str:
        """Executa ``fn(name, args)`` usando cache em leituras conhecidas e invalidando em escritas."""
        rule = _classify(name)
        if rule is None:
            return fn(name, args)
        domain, is_write = rule
        if is_write:
            result = fn(name, args)
            try:
                self._backend.delete_prefix(f"central_ia:tool:{domain}:")
            except (OSError, TimeoutError) as error:
                _LOGGER.debug("falha ao invalidar cache (%s): %s", domain, error)
            return result

        key = _cache_key(domain, name, args)
        try:
            cached = self._backend.get(key)
        except (OSError, TimeoutError) as error:
            _LOGGER.debug("cache get indisponível (%s): %s", name, error)
            cached = None
        if cached is not None:
            return cached

        result = fn(name, args)
        if not result.startswith("Erro:"):
            try:
                self._backend.setex(key, self._ttl, result)
            except (OSError, TimeoutError) as error:
                _LOGGER.debug("cache setex indisponível (%s): %s", name, error)
        return result
