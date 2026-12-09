"""Validação estrita dos contratos recebidos de agentes."""

import json
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import PureWindowsPath
from uuid import UUID, uuid4

AGENTS = {"controller", "codex", "claude", "gemini", "local-coding"}
STATES = {
    "pending",
    "planning",
    "executing",
    "verifying",
    "reviewing",
    "completed",
    "retryable",
    "waiting_for_agent",
    "needs_attention",
    "failed",
}


class ProtocolError(ValueError):
    """Entrada fora do contrato, sem incluir conteúdo recusado."""


def _require(condition: bool) -> None:
    if not condition:
        raise ProtocolError("Mensagem fora do contrato")


def _text(value: object, limit: int, *, empty: bool = False) -> bool:
    if not isinstance(value, str):
        return False
    try:
        return (empty or bool(value.strip())) and len(value.encode("utf-8")) <= limit
    except UnicodeError:
        return False


def _uuid(value: object) -> None:
    _require(isinstance(value, str))
    try:
        _require(str(UUID(value)) == value)
    except (ValueError, TypeError, AttributeError):
        raise ProtocolError("Identificador inválido") from None


def validate_path(value: object) -> str:
    """Aceita somente caminhos relativos portáveis, sem aliases Windows."""
    _require(_text(value, 240))
    path = PureWindowsPath(value)
    _require(not path.drive and not path.root and "\\" not in value)
    _require(
        all(
            part not in {"", ".", ".."}
            and not part.endswith((" ", "."))
            and not PureWindowsPath(part).is_reserved()
            for part in value.split("/")
        )
    )
    _require(not any(char in value for char in ':*?"<>|\x00'))
    return value


@dataclass(frozen=True)
class Task:
    """Objetivo e fronteira de escrita definidos pelo operador."""

    task_id: str
    objective: str
    allowed_files: tuple[str, ...]

    def __post_init__(self) -> None:
        """Valida a tarefa na sua construção."""
        _uuid(self.task_id)
        _require(_text(self.objective, 8192))
        _require(isinstance(self.allowed_files, tuple) and 1 <= len(self.allowed_files) <= 4)
        for path in self.allowed_files:
            validate_path(path)
        _require(len({p.casefold() for p in self.allowed_files}) == len(self.allowed_files))


@dataclass(frozen=True)
class Envelope:
    """Mensagem identificada pelo controlador."""

    schema_version: int
    message_id: str
    task_id: str
    correlation_id: str
    sender: str
    recipient: str
    kind: str
    created_at: str
    payload: dict[str, object]

    def to_json(self) -> str:
        """Serializa sem adicionar campos implícitos."""
        return json.dumps(asdict(self), ensure_ascii=False)


def _pairs(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result = {}
    for key, value in pairs:
        _require(key not in result)
        result[key] = value
    return result


def _strings(value: object, limit: int = 20) -> bool:
    return (
        isinstance(value, list) and len(value) <= limit and all(_text(item, 2048) for item in value)
    )


def _payload(kind: str, payload: object, task: Task) -> None:
    keys = {
        "task": {"objective", "allowed_files"},
        "result": {"files"},
        "review": {"approved", "findings"},
        "checkpoint": {"state", "decisions", "files", "checks", "pending"},
        "availability": {"status", "error_code"},
    }
    _require(kind in keys and isinstance(payload, dict))
    _require(set(payload) == keys[kind])
    if kind == "task":
        _require(payload["objective"] == task.objective)
        _require(payload["allowed_files"] == list(task.allowed_files))
    elif kind == "result":
        files = payload["files"]
        _require(isinstance(files, dict) and 1 <= len(files) <= 4)
        _require(
            all(
                path in task.allowed_files and _text(code, 32768, empty=True)
                for path, code in files.items()
            )
        )
    elif kind == "review":
        _require(type(payload["approved"]) is bool and _strings(payload["findings"]))
    elif kind == "checkpoint":
        _require(isinstance(payload["state"], str) and payload["state"] in STATES)
        _require(_strings(payload["decisions"]) and _strings(payload["checks"]))
        _require(_text(payload["pending"], 2048, empty=True))
        files = payload["files"]
        _require(isinstance(files, dict) and set(files) <= set(task.allowed_files))
        _require(
            all(
                value is None
                or (
                    isinstance(value, str)
                    and len(value) == 64
                    and all(c in "0123456789abcdef" for c in value)
                )
                for value in files.values()
            )
        )
    else:
        _require(
            payload["status"]
            in {"unknown", "available", "limited", "unavailable", "recovering", "permission_denied"}
        )
        _require(payload["error_code"] is None or _text(payload["error_code"], 64))


def parse_message(raw: str, task: Task) -> Envelope:
    """Valida JSON, envelope e payload sem coerções ou erros com dados brutos."""
    _require(_text(raw, 65536))
    try:
        data = json.loads(raw, object_pairs_hook=_pairs)
        _require(isinstance(data, dict) and set(data) == set(Envelope.__dataclass_fields__))
        _require(type(data["schema_version"]) is int and data["schema_version"] == 1)
        for key in ("message_id", "task_id", "correlation_id"):
            _uuid(data[key])
        _require(data["task_id"] == task.task_id)
        _require(data["sender"] in AGENTS and data["recipient"] in AGENTS)
        _require(data["recipient"] == "controller" or data["sender"] == "controller")
        timestamp = datetime.fromisoformat(data["created_at"])
        _require(timestamp.utcoffset() is not None and timestamp.utcoffset().total_seconds() == 0)
        _payload(data["kind"], data["payload"], task)
        return Envelope(**data)
    except (ValueError, TypeError, KeyError, AttributeError, RecursionError):
        raise ProtocolError("Mensagem fora do contrato") from None


def make_message(
    task: Task,
    sender: str,
    recipient: str,
    kind: str,
    payload: dict[str, object],
    correlation_id: str | None = None,
) -> Envelope:
    """Gera metadados locais e valida a mensagem antes de persistir."""
    msg = Envelope(
        1,
        str(uuid4()),
        task.task_id,
        correlation_id or task.task_id,
        sender,
        recipient,
        kind,
        datetime.now(timezone.utc).isoformat(),
        payload,
    )
    return parse_message(msg.to_json(), task)
