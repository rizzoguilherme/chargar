"""Ponte e5 de MCP stdio para o HTTP autenticado existente, sem proxy de modelo."""

import asyncio
import concurrent.futures
import logging
import os
import sys
import threading
from pathlib import Path
from typing import Any

from central_ia.mcp_budget import BudgetExceeded, MonthlyBudget
from central_ia.mcp_client import read_token_file
from central_ia.mcp_http_server import Tool, create_server

_ALLOWED = {
    "headroom": {"headroom_compress", "headroom_retrieve", "headroom_stats"},
    "brave": {"brave_web_search"},
}


def monthly_budget(path: Path, cents: int, request_micro_usd: int) -> MonthlyBudget:
    """Converte teto em centavos e custo por chamada em limite mensal inteiro."""
    if any(type(value) is not int or value <= 0 for value in (cents, request_micro_usd)):
        raise ValueError("teto e custo por chamada devem ser inteiros positivos")
    return MonthlyBudget(path, {"brave": cents * 10_000 // request_micro_usd})


def gateway_tools(kind: str, backend: Any, budget: MonthlyBudget | None = None) -> dict[str, Tool]:
    """Expõe somente a lista fechada de ferramentas do gateway escolhido."""
    if kind not in _ALLOWED or (kind == "brave" and budget is None):
        raise ValueError("gateway ou orçamento inválido")

    def handler(name: str) -> Any:
        def call(arguments: dict[str, Any]) -> str:
            if budget is not None:
                try:
                    budget.charge("brave")
                except (BudgetExceeded, OSError):
                    raise ValueError("cota Brave indisponível ou esgotada") from None
            try:
                return backend.call(name, arguments)
            except Exception:
                # Erros do servidor podem conter consulta, conteúdo ou chave.
                raise ValueError("gateway indisponível; chamada não será repetida") from None

        return call

    tools = {
        item["name"]: Tool(
            item["name"], item.get("description", ""), item["inputSchema"], handler(item["name"])
        )
        for item in backend.tools
        if item["name"] in _ALLOWED[kind]
    }
    if set(tools) != _ALLOWED[kind]:
        raise ValueError("catálogo upstream incompleto")
    return tools


class StdioBackend:
    """Mantém uma sessão stdio; fila serial e ciclo MCP no mesmo task assíncrono."""

    def __init__(self, command: str, args: list[str], env: dict[str, str]) -> None:
        """Inicializa o filho sem shell; startup tem prazo de 60 segundos."""
        self._command, self._args, self._env = command, args, env
        self._jobs: asyncio.Queue[Any]
        self._loop: asyncio.AbstractEventLoop
        self._ready: concurrent.futures.Future[Any] = concurrent.futures.Future()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()
        self.tools = self._ready.result(timeout=60)

    def _run(self) -> None:
        try:
            asyncio.run(self._session())
        except Exception:
            if not self._ready.done():
                self._ready.set_exception(ValueError("falha ao iniciar MCP stdio"))

    async def _session(self) -> None:
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client

        self._loop = asyncio.get_running_loop()
        self._jobs = asyncio.Queue()
        params = StdioServerParameters(command=self._command, args=self._args, env=self._env)
        with open(os.devnull, "w", encoding="utf-8") as errors:
            async with stdio_client(params, errlog=errors) as (read, write):
                async with ClientSession(read, write) as client:
                    await client.initialize()
                    listing = await client.list_tools()
                    self._ready.set_result([t.model_dump(by_alias=True) for t in listing.tools])
                    while True:
                        job = await self._jobs.get()
                        if job is None:
                            return
                        name, arguments, result = job
                        try:
                            reply = await asyncio.wait_for(client.call_tool(name, arguments), 60)
                            if reply.is_error:
                                result.set_exception(ValueError("ferramenta upstream recusou"))
                            else:
                                result.set_result(
                                    "\n".join(
                                        part.text for part in reply.content if part.type == "text"
                                    )
                                )
                        except Exception:
                            result.set_exception(ValueError("sessão stdio interrompida"))
                            return

    def call(self, name: str, arguments: dict[str, Any]) -> str:
        """Uma chamada, sem retry; erros são sanitizados pelo handler HTTP."""
        if not self._thread.is_alive():
            raise ValueError("sessão stdio encerrada")
        result: concurrent.futures.Future[str] = concurrent.futures.Future()
        self._loop.call_soon_threadsafe(self._jobs.put_nowait, (name, arguments, result))
        return result.result(timeout=65)

    def close(self) -> None:
        """Fecha a sessão e o filho ao terminar o servidor."""
        if self._thread.is_alive() and not self._loop.is_closed():
            self._loop.call_soon_threadsafe(self._jobs.put_nowait, None)
        self._thread.join(timeout=5)

    def wait(self) -> None:
        """Espera falha/encerramento do filho para systemd reiniciar o gateway."""
        self._thread.join()


def main() -> None:
    """Escuta apenas loopback, com Bearer obrigatório e orçamento Brave persistente."""
    kind = sys.argv[1] if len(sys.argv) == 2 else ""
    if kind not in _ALLOWED:
        raise ValueError("use headroom ou brave")
    token = read_token_file(os.environ["MCP_TOKEN_FILE"])
    env = {
        key: os.environ[key]
        for key in ("PATH", "HOME", "SYSTEMROOT", "TEMP", "TMP")
        if key in os.environ
    }
    budget, lock = None, None
    root = Path.cwd()
    if kind == "headroom":
        env.update(HEADROOM_OFFLINE="1", HEADROOM_WORKSPACE_DIR=str(root / "var/headroom"))
        command, args = str(root / ".venv-gateways/bin/headroom"), ["mcp", "serve"]
    else:
        import fcntl

        key_file = Path(os.environ["BRAVE_API_KEY_FILE"])
        if not key_file.is_file() or key_file.stat().st_mode & 0o077:
            raise ValueError("arquivo privado Brave ausente ou permissões inválidas")
        path = root / "var/brave-budget.json"
        path.parent.mkdir(mode=0o700, exist_ok=True)
        lock = path.with_suffix(".lock").open("a", encoding="utf-8")
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        budget = monthly_budget(
            path, int(os.environ["BRAVE_MONTHLY_CENTS"]), int(os.environ["BRAVE_REQUEST_MICRO_USD"])
        )
        env.update(
            BRAVE_API_KEY_FILE=str(key_file),
            BRAVE_MCP_TRANSPORT="stdio",
            BRAVE_MCP_ENABLED_TOOLS="brave_web_search",
        )
        command = "/usr/bin/node"
        args = [str(root / ".mcp-brave/node_modules/@brave/brave-search-mcp-server/dist/index.js")]
    backend = StdioBackend(command, args, env)
    server = create_server(
        "127.0.0.1",
        8710 if kind == "headroom" else 8711,
        token,
        gateway_tools(kind, backend, budget),
    )
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        backend.wait()
        raise ValueError("MCP stdio encerrado; reinício necessário")
    finally:
        server.shutdown()
        server.server_close()
        backend.close()
        if lock is not None:
            lock.close()


if __name__ == "__main__":
    logging.basicConfig(level=logging.WARNING)
    logging.getLogger("mcp").setLevel(logging.CRITICAL)
    try:
        main()
    except (Exception, KeyboardInterrupt):
        logging.error("gateway encerrado; confira configuração, credenciais e orçamento")
        raise SystemExit(1) from None
