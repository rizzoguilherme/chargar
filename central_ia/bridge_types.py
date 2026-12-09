"""Tipos compartilhados da ponte de agentes: pedido, resultado e executor (ver o spec da ponte)."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Literal

TaskKind = Literal["imagem", "consulta", "video"]
TASK_KINDS: tuple[str, ...] = ("imagem", "consulta", "video")
AGENTS: tuple[str, ...] = ("claude", "codex", "agy")
# `agy` é conhecido mas desligado até se provar que `--mode plan` é só leitura (cota esgotada em 03/11).
AGY_DISABLED = "agy indisponível: só leitura não foi provada"
DISABLED_AGENTS: dict[str, str] = {
    "agy": AGY_DISABLED,
    "codex": "codex indisponível: leitura de disco não foi isolada",
}
MAX_PROMPT_CHARS = 8000
MAX_TIMEOUT_S = 600
MAX_FILE_BYTES = 5 * 1024 * 1024
MAX_FILES = 2


class BridgeError(RuntimeError):
    """Falha sanitizada da ponte; a mensagem é fixa e nunca carrega prompt nem saída do CLI."""


@dataclass(frozen=True)
class TaskRequest:
    """Tarefa delegada a um CLI oficial; `agent` só vale em `consulta`."""

    kind: TaskKind
    prompt: str
    timeout_s: float = 300.0
    agent: str = ""
    model: str = "sonnet"
    effort: str = "medium"
    video_mode: str = "claude"


@dataclass(frozen=True)
class BridgeFile:
    """Arquivo gerado na pasta de saída da tarefa (caminho no PC)."""

    name: str
    path: str
    size: int


@dataclass(frozen=True)
class TaskResult:
    """Texto final do CLI e os arquivos gerados."""

    text: str
    files: tuple[BridgeFile, ...] = ()
    model: str = ""
    effort: str = ""
    usage: dict[str, int] | None = None
    cost_usd: float | None = None
    video_mode: str = ""
    video_tokens: int = 0
    video_seconds: float = 0.0
    video_warning: str = ""
    fallback_notice: str = ""


Runner = Callable[[TaskRequest, Path], TaskResult]
