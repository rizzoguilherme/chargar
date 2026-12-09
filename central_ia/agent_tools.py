"""Ferramenta local `delegar`: o Chargar pede imagem ou consulta aos CLIs oficiais pela ponte do PC.

A ponte (`agent_bridge.py`) roda no PC do operador; aqui só há o cliente. Imagens recebidas vão ao
dono pelo Telegram e o caminho do arquivo no PC volta ao modelo (para anexar ao Notion ou ao
Obsidian, sempre atrás da aprovação pelo cartão). O pedido nunca vai a log. A recusa de `delegar` depois
de ler dados privados fica em `code_mode.py`.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any, Protocol

from central_ia.bridge_client import (
    BridgeBusy,
    BridgeClient,
    BridgeTimeout,
    BridgeUnavailable,
)
from central_ia.bridge_types import (
    AGENTS,
    DISABLED_AGENTS,
    MAX_PROMPT_CHARS,
    BridgeError,
    TaskRequest,
    TaskResult,
)
from central_ia.code_mode import LocalTool
from central_ia.telegram import TelegramError

_LOGGER = logging.getLogger(__name__)
_TOOL_NAME = "delegar"
_DESCRIPTION = (
    "Delega ao PC do operador. tipo 'imagem': o Codex gera uma imagem e a envia ao Telegram. tipo "
    "'consulta': pergunta avulsa, só texto e só leitura, ao claude (codex e agy estão "
    "indisponíveis), sem memória entre pedidos. Nunca ponha dado de notas, agenda ou pessoal no "
    "pedido. Devolve o texto (e o caminho da imagem no PC)."
)
_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "tipo": {"type": "string", "enum": ["imagem", "consulta"]},
        "agente": {
            "type": "string",
            "enum": list(AGENTS),
            "description": "Só em consulta: claude, codex ou agy",
        },
        "pedido": {"type": "string", "description": "O que fazer, só com assunto público"},
    },
    "required": ["tipo", "pedido"],
}
_AGENT_COMMANDS = re.compile(
    r"^/(claude|codex|agy)(?:@\w+)?(?:\s+(.*))?$", re.DOTALL | re.IGNORECASE
)
_UNAVAILABLE = "A ponte do PC não responde. Peça /ligar para ligar o PC e tente de novo."
_BUSY = "A ponte está ocupada agora; tente de novo em instantes."
_TIMEOUT = "A ponte demorou demais e pode ainda estar trabalhando; tente de novo em alguns minutos."
_FAILED = "A ponte falhou ao executar o pedido."


class _Submitter(Protocol):
    def submit(self, request: TaskRequest) -> TaskResult: ...

    def get_usage(self) -> dict[str, object]: ...

    def session(
        self, action: str, name: str = "", text: str = "", *, expected: str = ""
    ) -> dict[str, object]: ...


class AgentTools:
    """`delegar(tipo, agente, pedido)`: chama a ponte; imagens vão ao dono, consultas voltam como texto."""

    def __init__(
        self, client: _Submitter, send_photo: Callable[[str, bytes], object] | None = None
    ) -> None:
        """`send_photo(nome, bytes)` envia ao dono; sem ele as imagens só têm o caminho no PC."""
        self._client = client
        self._send_photo = send_photo

    def local_tools(self) -> dict[str, LocalTool]:
        """A ferramenta que o modelo vê."""
        return {_TOOL_NAME: (_DESCRIPTION, _SCHEMA, self.delegate)}

    def delegate(self, arguments: dict[str, Any]) -> str:
        """Valida o pedido, chama a ponte e devolve texto curto; nunca levanta por falha da ponte."""
        kind, prompt = arguments.get("tipo"), arguments.get("pedido")
        if kind in ("pesquisa", "geral"):
            return "A ponte só gera imagem ou faz consulta; use as ferramentas MCP para pesquisa."
        if kind == "consulta":
            return self.consult(arguments.get("agente"), prompt)
        if kind != "imagem":
            return "Tipo inválido: use imagem ou consulta."
        if not isinstance(prompt, str) or not prompt.strip() or len(prompt) > MAX_PROMPT_CHARS:
            return f"Pedido vazio ou acima de {MAX_PROMPT_CHARS} caracteres."
        result = self._submit(TaskRequest(kind=kind, prompt=prompt.strip()))
        if isinstance(result, str):
            return result
        _LOGGER.info("delegar kind=%s resultado=ok arquivos=%d", kind, len(result.files))
        return "\n".join([result.text, *(self._deliver(file) for file in result.files)]).strip()

    def consult(
        self, agent: object, prompt: object, model: str = "sonnet", effort: str = "medium"
    ) -> str:
        """Pergunta ao Claude; agentes desligados respondem sem chamar a ponte."""
        if not isinstance(agent, str) or agent not in AGENTS:
            return "Agente inválido: use claude ou codex."
        if agent in DISABLED_AGENTS:
            return DISABLED_AGENTS[agent]
        if not isinstance(prompt, str) or not prompt.strip() or len(prompt) > MAX_PROMPT_CHARS:
            return f"Pedido vazio ou acima de {MAX_PROMPT_CHARS} caracteres."
        if model not in {"sonnet", "opus", "haiku"}:
            return "Modelo inválido: use sonnet, opus ou haiku."
        if effort not in {"low", "medium", "high"}:
            return "Effort inválido: use low, medium ou high."
        result = self._submit(
            TaskRequest(
                kind="consulta", prompt=prompt.strip(), agent=str(agent), model=model, effort=effort
            )
        )
        if isinstance(result, str):
            return result
        _LOGGER.info("delegar kind=consulta agente=%s resultado=ok", agent)
        if agent != "claude" or result.usage is None:
            return result.text
        tokens = result.usage.get("input", 0) + result.usage.get("output", 0)
        return f"🟣 Claude · {result.model or model} · effort {result.effort or effort} · {tokens} tokens\n\n{result.text}"

    def usage(self) -> dict[str, object] | None:
        """Busca agregados de uso; falha de disponibilidade vira ausência, sem inventar zeros."""
        try:
            return self._client.get_usage()
        except (BridgeUnavailable, BridgeBusy, BridgeTimeout, BridgeError):
            return None

    def session(
        self, action: str, name: str = "", text: str = "", *, expected: str = ""
    ) -> dict[str, object]:
        """Sessões são comandos do dono; não são ferramentas expostas ao modelo."""
        try:
            return self._client.session(action, name, text, expected=expected)
        except (BridgeUnavailable, BridgeBusy, BridgeTimeout, BridgeError):
            return {"text": "Wire do Maestri desligado", "refused": True}

    def analyze_video(self, url: str, mode: str = "claude") -> str:
        """Executa análise direta de uma URL; vídeo e resposta não entram no histórico do Chargar."""
        if mode not in {"claude", "gemma"}:
            return "Uso: /video <url> [resumo]"
        result = self._submit(TaskRequest(kind="video", prompt=url, video_mode=mode))
        if isinstance(result, str):
            return result
        blocks = []
        if result.fallback_notice:
            blocks.append(result.fallback_notice)
        if result.video_mode == "A" and result.usage is not None:
            tokens = result.usage.get("input", 0) + result.usage.get("output", 0)
            blocks.append(
                f"🟣 Claude · {result.model or 'sonnet'} · effort "
                f"{result.effort or 'medium'} · {tokens} tokens"
            )
        blocks.append(result.text)
        if result.video_mode in {"A", "B"}:
            footer = (
                f"vídeo: {result.video_tokens} tokens, modo {result.video_mode}, "
                f"{result.video_seconds:.1f} s"
            )
            if result.video_warning:
                footer += f" · {result.video_warning}"
            blocks.append(footer)
        return "\n\n".join(block for block in blocks if block)

    def _submit(self, request: TaskRequest) -> TaskResult | str:
        """Envia à ponte; falha vira uma mensagem curta fixa (nunca o pedido nem a saída do CLI)."""
        try:
            return self._client.submit(request)
        except BridgeUnavailable:
            return _UNAVAILABLE
        except BridgeBusy:
            return _BUSY
        except BridgeTimeout:
            return _TIMEOUT
        except BridgeError:
            return _FAILED

    def _deliver(self, file: Any) -> str:
        """Envia a imagem ao dono, se possível, e diz onde ela está no PC."""
        sent = False
        if self._send_photo is not None and file.data is not None:
            try:
                self._send_photo(file.name, file.data)
                sent = True
            except TelegramError:
                _LOGGER.warning("delegar: imagem não enviada ao Telegram")
        status = "enviada ao Telegram" if sent else "não foi enviada ao Telegram"
        return f"[Imagem {file.name} {status}; arquivo no PC: {file.path}]"


_THINK_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "passos": {"type": "array", "items": {"type": "string"}, "description": "Passos do plano"}
    },
    "required": ["passos"],
}
_MAX_STEPS = 20
_MAX_STEP_CHARS = 500


def _think(arguments: dict[str, Any]) -> str:
    """Devolve os passos numerados; não consulta nada nem usa rede."""
    steps = arguments.get("passos")
    if (
        not isinstance(steps, list)
        or not 1 <= len(steps) <= _MAX_STEPS
        or not all(isinstance(step, str) and step.strip() for step in steps)
    ):
        return f"Informe de 1 a {_MAX_STEPS} passos em texto."
    return "\n".join(f"{n}. {step.strip()[:_MAX_STEP_CHARS]}" for n, step in enumerate(steps, 1))


def parse_agent_command(text: str) -> tuple[str, str] | None:
    """`/claude pergunta`, `/codex@Bot pergunta` ou `/agy` → (agente, pergunta)."""
    match = _AGENT_COMMANDS.match(text.strip())
    if match is None:
        return None
    return match.group(1).lower(), (match.group(2) or "").strip()


def parse_agent_command_options(text: str) -> tuple[str, str, str, str] | None:
    """Separa modelo e effort opcionais do comando direto do Claude."""
    match = _AGENT_COMMANDS.match(text.strip())
    if match is None:
        return None
    agent = match.group(1).lower()
    words = (match.group(2) or "").strip().split()
    model, effort = "sonnet", "medium"
    while words and "=" in words[0]:
        key, value = words.pop(0).split("=", 1)
        if key == "modelo":
            model = value
        elif key == "effort":
            effort = value
        else:
            break
    return agent, " ".join(words), model, effort


def thinking_tools() -> dict[str, LocalTool]:
    """`pensar(passos)`: o modelo organiza o raciocínio em passos numerados, sem rede."""
    description = "Organiza o raciocínio em passos numerados antes de agir; não busca nada."
    return {"pensar": (description, _THINK_SCHEMA, _think)}


def load_agent_bridge(
    environ: Mapping[str, str],
    *,
    send_photo: Callable[[str, bytes], object] | None = None,
) -> AgentTools | None:
    """`AgentTools` se `BRIDGE_URL` existir; `ValueError` se `BRIDGE_TOKEN_FILE` ou a URL forem inválidos."""
    url = environ.get("BRIDGE_URL", "").strip()
    if not url:
        return None
    try:
        token = Path(environ.get("BRIDGE_TOKEN_FILE", "")).read_text(encoding="utf-8").strip()
    except OSError:
        raise ValueError("BRIDGE_TOKEN_FILE ilegível") from None
    return AgentTools(BridgeClient(url, token), send_photo)


def load_agent_tools(
    environ: Mapping[str, str],
    *,
    send_photo: Callable[[str, bytes], object] | None = None,
) -> dict[str, LocalTool]:
    """`delegar` se `BRIDGE_URL` existir; mesmas falhas de `load_agent_bridge`."""
    bridge = load_agent_bridge(environ, send_photo=send_photo)
    return bridge.local_tools() if bridge is not None else {}
