"""Uso Codex por resposta em rollout explicitamente vinculado, sem conteúdo de mensagens."""

import json
import re
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID

from central_ia.claude_usage import CoordinatorTurn

_IDENTIFIER = re.compile(r"[A-Za-z0-9_.-]{1,200}")
_COUNTERS = (
    "input_tokens",
    "cached_input_tokens",
    "cache_write_input_tokens",
    "output_tokens",
    "reasoning_output_tokens",
    "total_tokens",
)
_MAX_INTEGER = 2**63 - 1


@dataclass(frozen=True, slots=True)
class CodexTurn(CoordinatorTurn):
    """Contadores normalizados e assinatura dos seis contadores originais da resposta."""

    usage_fingerprint: str


def _identifier(value: object) -> str:
    if not isinstance(value, str) or not _IDENTIFIER.fullmatch(value):
        raise ValueError("Identificador ou modelo Codex inválido")
    return value


def _session(value: str) -> str:
    try:
        canonical = str(UUID(value))
    except (ValueError, TypeError, AttributeError):
        raise ValueError("UUID Codex inválido") from None
    if canonical != value:
        raise ValueError("UUID Codex deve ser canônico")
    return canonical


def _cwd(value: object) -> Path:
    if not isinstance(value, str) or not value or len(value) > 4096 or "\x00" in value:
        raise ValueError("cwd Codex inválido")
    path = Path(value)
    if not path.is_absolute():
        raise ValueError("cwd Codex deve ser absoluto")
    return path.resolve()


def _rows(path: Path) -> Iterator[dict]:
    with path.open(encoding="utf-8") as stream:
        for raw in stream:
            if not raw.strip():
                continue
            try:
                row = json.loads(raw)
            except json.JSONDecodeError:
                raise ValueError(
                    "JSON Codex inválido ou parcial; tente após concluir a gravação"
                ) from None
            if not isinstance(row, dict):
                raise ValueError("Registro Codex deve ser objeto JSON")
            yield row


def _metadata(payload: dict, session_id: str, cwd: Path) -> None:
    if payload.get("id") != session_id or _cwd(payload.get("cwd")) != cwd:
        raise ValueError("Identidade session_meta/cwd Codex divergente")
    if "session_id" in payload and payload["session_id"] != session_id:
        raise ValueError("Identidade session_meta Codex divergente")


def validate_rollout(path: Path, *, session_id: str, cwd: Path) -> None:
    """Valida a identidade inicial antes de abrir a tarefa, sem exigir respostas ainda."""
    session_id = _session(session_id)
    expected_cwd = _cwd(str(cwd))
    first = next(_rows(path), None)
    if first is None or first.get("type") != "session_meta":
        raise ValueError("Rollout Codex sem session_meta inicial")
    payload = first.get("payload")
    if not isinstance(payload, dict):
        raise ValueError("session_meta Codex inválido")
    _metadata(payload, session_id, expected_cwd)


def _timestamp(value: object) -> datetime:
    if not isinstance(value, str):
        raise ValueError("Timestamp Codex ausente")
    try:
        result = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise ValueError("Timestamp Codex inválido") from None
    if result.tzinfo is None or result.utcoffset() is None:
        raise ValueError("Timestamp Codex sem fuso")
    return result.astimezone(UTC)


def _usage(value: object) -> tuple[int, ...]:
    if not isinstance(value, dict):
        raise ValueError("usage Codex ausente")
    counters = tuple(value.get(key) for key in _COUNTERS)
    if any(type(counter) is not int or not 0 <= counter <= _MAX_INTEGER for counter in counters):
        raise ValueError("Contadores Codex devem ser inteiros não negativos representáveis")
    input_, cached, written, output, reasoning, total = counters
    if cached > input_ or reasoning > output or total != input_ + output:
        raise ValueError("Limites ou total dos contadores Codex inconsistentes")
    if written:
        raise ValueError("cache_write Codex não zero sem semântica comprovada")
    return counters


def read_codex_turns(
    path: Path, since: datetime, until: datetime, *, session_id: str, cwd: Path
) -> list[CoordinatorTurn]:
    """Lê somente usage por resposta em [since, until); rejeita dados ambíguos/incompletos."""
    if any(dt.tzinfo is None or dt.utcoffset() is None for dt in (since, until)) or since >= until:
        raise ValueError("Janela Codex deve ser consciente de fuso e crescente")
    session_id = _session(session_id)
    expected_cwd = _cwd(str(cwd))
    models: dict[str, str] = {}
    seen: dict[str, CodexTurn] = {}
    metadata_seen = False
    rows = list(_rows(path))
    for row in rows:
        kind = row.get("type")
        if not metadata_seen and kind != "session_meta":
            raise ValueError("Rollout Codex sem session_meta inicial")
        if kind not in ("session_meta", "turn_context", "token_usage_record"):
            continue
        payload = row.get("payload")
        if not isinstance(payload, dict):
            raise ValueError("Payload Codex inválido")
        if kind == "session_meta":
            _metadata(payload, session_id, expected_cwd)
            metadata_seen = True
            continue
        if kind == "turn_context":
            turn_id = _identifier(payload.get("turn_id"))
            model = _identifier(payload.get("model"))
            if _cwd(payload.get("cwd")) != expected_cwd:
                raise ValueError("cwd do turno Codex divergente")
            if turn_id in models and models[turn_id] != model:
                raise ValueError("Modelo do turno Codex conflitante")
            models[turn_id] = model
            continue
    if not metadata_seen:
        raise ValueError("Rollout Codex sem session_meta inicial")
    for row in rows:
        if row.get("type") != "token_usage_record":
            continue
        payload = row["payload"]
        if payload.get("thread_id") != session_id or payload.get("session_id") != session_id:
            raise ValueError("Identidade thread/session Codex divergente")
        turn_id = _identifier(payload.get("turn_id"))
        model = models.get(turn_id)
        if model is None or ("model" in payload and payload["model"] != model):
            raise ValueError("Resposta Codex sem modelo vinculado ou com modelo divergente")
        response_id = _identifier(payload.get("response_id"))
        counters = _usage(payload.get("usage"))
        input_, cached, written, output, _, _ = counters
        turn = CodexTurn(
            message_id=f"codex:{session_id}:{response_id}",
            timestamp=_timestamp(row.get("timestamp")),
            model=model,
            input_tokens=input_ - cached,
            cache_write_tokens=written,
            cache_read_tokens=cached,
            output_tokens=output,
            usage_fingerprint=json.dumps(counters, separators=(",", ":")),
        )
        previous = seen.get(turn.message_id)
        if previous is not None and previous != turn:
            raise ValueError("Resposta Codex duplicada com valores conflitantes")
        seen[turn.message_id] = turn
    turns = [turn for turn in seen.values() if since <= turn.timestamp < until]
    if not turns:
        raise ValueError("Nenhum contador por resposta Codex na janela")
    return sorted(turns, key=lambda turn: turn.timestamp)
