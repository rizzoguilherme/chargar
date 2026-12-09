"""Servidor local do Chargar no PC para o Jarvis (`POST /voz` em `127.0.0.1:8086`).

Conecta diretamente o `llama-server` (`127.0.0.1:8080`, modelo padrão `qwen3.5-9b-abliterated`)
e ferramentas locais com cache em Redis (`127.0.0.1:6379`), evitando saltos pela Tailscale até
a VM e5 durante interações de voz no PC.
"""

from __future__ import annotations

import argparse
from collections.abc import Mapping
from dataclasses import dataclass
from http.server import ThreadingHTTPServer
import logging
import os
from pathlib import Path
import threading
from typing import Any, Protocol

from central_ia.agent_chat import ChatClient, ChatConfig, Conversation
from central_ia.mcp_client import McpError, McpHttpClient, McpServer, read_token_file
from central_ia.memoria_compartilhada import (
    DEFAULT_AGENTMEMORY_TOOLS,
    CompositeToolProvider,
    FilteredToolProvider,
)
from central_ia.tool_cache import RespRedisBackend, ToolCache
from central_ia.voz_http import create_voice_server

_LOGGER = logging.getLogger(__name__)
_DEFAULT_SYSTEM_PROMPT = (
    "Você é o Jarvis/Chargar local da Central de IA. Responda em português do Brasil de forma "
    "direta, natural e concisa (adequada para leitura em voz alta). Nunca afirme ter executado "
    "uma ação sem ter chamado a ferramenta correspondente."
)


class ToolProvider(Protocol):
    """Contrato mínimo de roteador de ferramentas consumido por `Conversation`."""

    def definitions(self) -> list[dict[str, Any]]:
        """Retorna as definições OpenAI das ferramentas."""

    def call(self, name: str, arguments: dict[str, Any]) -> str:
        """Executa a ferramenta ``name`` com ``arguments``."""


class ReplyTarget(Protocol):
    """Contrato mínimo de conversa para atendimento síncrono de `/voz`."""

    def reply(self, user_text: str) -> str:
        """Processa uma fala do usuário e retorna a resposta em texto."""


@dataclass(frozen=True)
class LocalChargarConfig:
    """Configuração do servidor Chargar Local no PC."""

    host: str = "127.0.0.1"
    port: int = 8086
    voice_token: str = ""
    llm_url: str = "http://127.0.0.1:8080"
    model: str = "qwen3.5-9b-abliterated"
    llm_api_key: str = "local"
    redis_host: str = "127.0.0.1"
    redis_port: int = 6379
    cache_ttl_seconds: int = 120
    casa_url: str = "http://127.0.0.1:8700"
    casa_token_file: str = ""
    agentmemory_url: str = "http://127.0.0.1:3111/mcp"
    agentmemory_token_file: str = ""


class CachedToolRouter:
    """Envolve um roteador de ferramentas com `ToolCache` (degradação graciosa se Redis cair)."""

    def __init__(self, inner: ToolProvider | None, cache: ToolCache) -> None:
        self._inner = inner
        self._cache = cache

    def definitions(self) -> list[dict[str, Any]]:
        """Retorna as definições de ferramentas disponíveis."""
        if self._inner is None:
            return []
        return self._inner.definitions()

    def call(self, name: str, arguments: dict[str, Any]) -> str:
        """Executa a ferramenta usando cache curto para leituras conhecidas."""
        if self._inner is None:
            return f"Erro: ferramenta '{name}' indisponível no modo sem MCP."
        return self._cache.call(name, arguments, self._inner.call)


class _McpAdapter:
    """Adapta `McpHttpClient` ao protocolo `ToolProvider` esperado por `Conversation`."""

    def __init__(self, client: McpHttpClient) -> None:
        self._client = client

    def definitions(self) -> list[dict[str, Any]]:
        defs: list[dict[str, Any]] = []
        for tool in self._client.list_tools():
            defs.append(
                {
                    "type": "function",
                    "function": {
                        "name": tool["name"],
                        "description": str(tool.get("description") or "")[:150],
                        "parameters": tool.get("inputSchema")
                        or {"type": "object", "properties": {}},
                    },
                }
            )
        return defs

    def call(self, name: str, arguments: dict[str, Any]) -> str:
        return str(self._client.call_tool(name, arguments))


def _build_mcp_router(config: LocalChargarConfig) -> ToolProvider | None:
    providers: list[ToolProvider] = []
    token_path = config.casa_token_file.strip()
    if token_path and Path(token_path).is_file():
        token = read_token_file(token_path)
        providers.append(
            _McpAdapter(
                McpHttpClient(
                    McpServer(
                        name="casa",
                        url=config.casa_url,
                        description="MCP casa local",
                        token=token,
                    )
                )
            )
        )
    mem_url = config.agentmemory_url.strip()
    mem_token_path = config.agentmemory_token_file.strip()
    if mem_url and mem_token_path and Path(mem_token_path).is_file():
        try:
            mem_token = read_token_file(mem_token_path)
            mem_adapter = _McpAdapter(
                McpHttpClient(
                    McpServer(
                        name="agentmemory",
                        url=mem_url,
                        description="Memória compartilhada local",
                        token=mem_token,
                    )
                )
            )
            providers.append(FilteredToolProvider(mem_adapter, DEFAULT_AGENTMEMORY_TOOLS))
        except McpError as error:
            _LOGGER.warning("agentmemory indisponível no chargar_local: %s", error)
    if not providers:
        return None
    if len(providers) == 1:
        return providers[0]
    return CompositeToolProvider(providers)


def build_conversation(config: LocalChargarConfig) -> Conversation:
    """Monta `Conversation` apontando para o `llama-server` local e cache Redis."""
    client = ChatClient(
        ChatConfig(
            base_url=config.llm_url,
            api_key=config.llm_api_key,
            model=config.model,
        )
    )
    cache = ToolCache(
        RespRedisBackend(host=config.redis_host, port=config.redis_port),
        ttl_seconds=config.cache_ttl_seconds,
    )
    tools = CachedToolRouter(_build_mcp_router(config), cache)
    return Conversation(client, system_prompt=_DEFAULT_SYSTEM_PROMPT, tools=tools)


def create_local_server(
    config: LocalChargarConfig,
    conversation: ReplyTarget,
) -> ThreadingHTTPServer:
    """Cria o servidor HTTP `POST /voz` em `127.0.0.1` com fila/lock por turno."""
    if config.host != "127.0.0.1":
        raise ValueError("chargar_local deve escutar exclusivamente em 127.0.0.1")
    turn_lock = threading.Lock()

    def _handle_voice(text: str) -> str:
        with turn_lock:
            return conversation.reply(text)

    return create_voice_server(config.host, config.port, config.voice_token, _handle_voice)


def config_from_env(values: Mapping[str, str]) -> LocalChargarConfig:
    """Lê configuração a partir de variáveis de ambiente."""
    token_file = values.get("CHARGAR_VOICE_TOKEN_FILE", ".env/voz-token.txt").strip()
    token = values.get("CHARGAR_VOICE_TOKEN", "").strip()
    if not token and token_file and Path(token_file).is_file():
        token = read_token_file(token_file)
    return LocalChargarConfig(
        host="127.0.0.1",
        port=int(values.get("CHARGAR_LOCAL_PORT", "8086")),
        voice_token=token,
        llm_url=values.get("CHARGAR_LOCAL_LLM_URL", "http://127.0.0.1:8080"),
        model=values.get("CHARGAR_LOCAL_MODEL", "qwen3.5-9b-abliterated"),
        llm_api_key=values.get("CHARGAR_LOCAL_API_KEY", "local"),
        redis_host=values.get("CHARGAR_REDIS_HOST", "127.0.0.1"),
        redis_port=int(values.get("CHARGAR_REDIS_PORT", "6379")),
        cache_ttl_seconds=int(values.get("CHARGAR_CACHE_TTL", "120")),
        casa_url=values.get("CHARGAR_CASA_URL", "http://127.0.0.1:8700"),
        casa_token_file=values.get("CHARGAR_CASA_TOKEN_FILE", ".env/mcp-casa.key"),
        agentmemory_url=values.get("AGENTMEMORY_URL", "http://127.0.0.1:3111/mcp"),
        agentmemory_token_file=values.get("AGENTMEMORY_TOKEN_FILE", ".env/agentmemory.key"),
    )


def main(argv: list[str] | None = None) -> int:
    """Ponto de entrada CLI do Chargar Local no PC."""
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    parser = argparse.ArgumentParser(description="Servidor local do Chargar para o Jarvis no PC.")
    parser.add_argument("--port", type=int, default=None, help="Porta local em 127.0.0.1.")
    parser.add_argument("--modelo", default=None, help="Modelo/preset no llama-server.")
    args = parser.parse_args(argv)

    env = dict(os.environ)
    if args.port is not None:
        env["CHARGAR_LOCAL_PORT"] = str(args.port)
    if args.modelo is not None:
        env["CHARGAR_LOCAL_MODEL"] = args.modelo
    cfg = config_from_env(env)
    convo = build_conversation(cfg)
    server = create_local_server(cfg, convo)
    _LOGGER.info(
        "chargar_local ouvindo em http://%s:%s/voz (modelo=%s)",
        cfg.host,
        cfg.port,
        cfg.model,
    )
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
