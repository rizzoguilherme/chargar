"""Tokens do coordenador lidos das transcrições `.jsonl` do Claude Code, sem conteúdo."""

from dataclasses import dataclass
from datetime import UTC, datetime
from json import JSONDecodeError, loads
from pathlib import Path


@dataclass(frozen=True, slots=True)
class CoordinatorTurn:
    """Representa uma mensagem de turn do coordenador."""

    message_id: str
    timestamp: datetime
    model: str
    input_tokens: int
    cache_write_tokens: int
    cache_read_tokens: int
    output_tokens: int

    @property
    def total_tokens(self) -> int:
        """Soma dos quatro contadores de tokens."""
        return (
            self.input_tokens
            + self.cache_write_tokens
            + self.cache_read_tokens
            + self.output_tokens
        )


def project_dir(projects_root: Path, cwd: Path) -> Path:
    """Resolve o caminho do projeto substituindo delimitadores por hífen."""
    name = str(cwd).translate(str.maketrans(":\\/.", "----"))
    return projects_root / name


def read_coordinator_turns(
    project: Path, since: datetime, until: datetime
) -> list[CoordinatorTurn]:
    """Lê turnos do coordenador dentro da janela especificada."""
    if any(value.tzinfo is None or value.utcoffset() is None for value in (since, until)):
        raise ValueError("since e until devem ser conscientes de fuso.")
    if not project.is_dir() and not project.is_file():
        return []

    seen: set[str] = set()
    turns: list[CoordinatorTurn] = []

    for path in [project] if project.is_file() else sorted(project.rglob("*.jsonl")):
        with path.open(encoding="utf-8") as lines:
            raw_lines = lines.read().splitlines()
        for raw in raw_lines:
            if not raw:
                continue
            try:
                data = loads(raw)
            except JSONDecodeError:
                continue
            if not isinstance(data, dict):
                continue
            if data.get("type") != "assistant":
                continue
            timestamp_str = data.get("timestamp")
            if not isinstance(timestamp_str, str):
                continue
            ts = _parse_timestamp(timestamp_str)
            if ts is None or not (since <= ts < until):
                continue
            message = data.get("message")
            if not isinstance(message, dict):
                continue
            mid = message.get("id")
            usage = message.get("usage")
            if not isinstance(mid, str) or not isinstance(usage, dict):
                continue
            if mid in seen:
                continue
            seen.add(mid)
            model = message.get("model", "")
            turns.append(
                CoordinatorTurn(
                    message_id=mid,
                    timestamp=ts,
                    model=model if isinstance(model, str) else "",
                    input_tokens=_to_int(usage.get("input_tokens")),
                    cache_write_tokens=_to_int(usage.get("cache_creation_input_tokens")),
                    cache_read_tokens=_to_int(usage.get("cache_read_input_tokens")),
                    output_tokens=_to_int(usage.get("output_tokens")),
                )
            )
    return sorted(turns, key=lambda t: t.timestamp)


def _parse_timestamp(ts: str) -> datetime | None:
    """Converte string ISO com Z para datetime UTC ou None em erro."""
    if ts.endswith("Z"):
        ts = ts[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(ts)
    except ValueError:
        return None
    if dt.tzinfo is None:
        return None
    return dt.astimezone(UTC)


def _to_int(value: object) -> int:
    """Converte valor para int ou retorna 0 se inválido."""
    return value if isinstance(value, int) and not isinstance(value, bool) else 0
