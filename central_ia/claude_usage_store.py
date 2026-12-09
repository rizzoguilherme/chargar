"""Persistência local e agregação de uso do Claude na Ponte do PC."""

from __future__ import annotations

import json
import logging
import math
import os
import re
import sys
import threading
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

LOGGER = logging.getLogger(__name__)
USAGE_FILE = Path("var/claude-usage.jsonl")
TOKENS = ("input", "output", "cache_creation", "cache_read")
_LOCK = threading.Lock()


def valid_model(model: object) -> bool:
    """Aceita apenas aliases e identificadores Claude, nunca texto livre."""
    if model == "gemma":
        return True
    return (
        isinstance(model, str)
        and len(model) <= 80
        and bool(re.fullmatch(r"(?:claude-)?(?:sonnet|opus|haiku)(?:-[0-9]+(?:\.[0-9]+)*)*", model))
    )


def daily_limit(environ: dict[str, str] | None = None) -> float | None:
    """Lê o teto diário (padrão US$ 5); vazio ou inválido desliga com aviso."""
    raw = (environ if environ is not None else os.environ).get("CHARGAR_CLAUDE_DAILY_USD", "5.00")
    try:
        limit = float(raw)
    except (TypeError, ValueError):
        LOGGER.warning("teto diário Claude inválido; teto desligado")
        return None
    if not math.isfinite(limit) or limit <= 0:
        LOGGER.warning("teto diário Claude desativado")
        return None
    return limit


def _rows(path: Path) -> list[dict[str, Any]]:
    """Lê linhas JSON válidas; linhas malformadas são ignoradas."""
    rows = []
    with _LOCK:
        try:
            with path.open("rb") as stream:
                for line in stream:
                    try:
                        row = json.loads(line.decode("utf-8"))
                    except (UnicodeError, ValueError, RecursionError):
                        continue
                    if isinstance(row, dict) and isinstance(row.get("timestamp"), str):
                        rows.append(row)
        except FileNotFoundError:
            return []
    return rows


def append_usage(
    path: Path,
    *,
    model: str,
    effort: str,
    usage: dict[str, int],
    cost_usd: float | None,
    kind: str = "consulta",
) -> None:
    """Acrescenta somente metadados e contadores, sem prompt ou resposta."""
    if (
        not valid_model(model)
        or effort not in {"low", "medium", "high"}
        or kind not in {"consulta", "video", "sessao"}
    ):
        raise ValueError("modelo ou effort inválido")
    row = {
        "timestamp": datetime.now().astimezone().isoformat(),
        "model": model,
        "kind": kind,
        "effort": effort,
        **{key: usage[key] for key in TOKENS},
        "cost_usd": cost_usd,
    }
    # A ponte tem um único processo; leitores e escritores compartilham o mesmo lock.
    with _LOCK:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a+b") as stream:
            if stream.tell():
                stream.seek(-1, os.SEEK_END)
                if stream.read(1) != b"\n":
                    stream.write(b"\n")
            stream.write((json.dumps(row, separators=(",", ":")) + "\n").encode("utf-8"))


def append_gemma_usage(path: Path, *, prompt_tokens: int, completion_tokens: int) -> None:
    """Registra tokens do llama-server no mesmo store, sem custo financeiro."""
    if type(prompt_tokens) is not int or type(completion_tokens) is not int:
        raise ValueError("tokens inválidos")
    if prompt_tokens < 0 or completion_tokens < 0:
        raise ValueError("tokens inválidos")
    row = {
        "timestamp": datetime.now().astimezone().isoformat(),
        "model": "gemma",
        "kind": "video",
        "prompt_tokens": prompt_tokens,
        "completion_tokens": completion_tokens,
        "cost_usd": None,
    }
    with _LOCK:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a+b") as stream:
            if stream.tell():
                stream.seek(-1, os.SEEK_END)
                if stream.read(1) != b"\n":
                    stream.write(b"\n")
            stream.write((json.dumps(row, separators=(",", ":")) + "\n").encode("utf-8"))


def summarize(path: Path, now: datetime | None = None) -> dict[str, Any]:
    """Soma chamadas por modelo em janelas locais hoje, 7 dias e mês."""
    local_now = (now or datetime.now().astimezone()).astimezone()
    today = local_now.date()
    month_start = today.replace(day=1)
    starts = {"today": today, "7_days": today - timedelta(days=6), "month": month_start}
    periods: dict[str, dict[str, dict[str, Any]]] = {name: {} for name in starts}
    for row in _rows(path):
        try:
            stamp = datetime.fromisoformat(row["timestamp"]).astimezone(local_now.tzinfo)
        except (ValueError, TypeError, OverflowError, OSError):
            continue
        model = row.get("model")
        if not valid_model(model):
            continue
        for period, first in starts.items():
            if stamp.date() < first or stamp.date() > today:
                continue
            bucket = periods[period].setdefault(
                model, {**{key: 0 for key in TOKENS}, "cost_usd": 0.0, "calls": 0}
            )
            for key in TOKENS:
                value = row.get(key, 0)
                if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
                    bucket[key] += value
            prompt_tokens, completion_tokens = (
                row.get("prompt_tokens", 0),
                row.get("completion_tokens", 0),
            )
            if isinstance(prompt_tokens, int) and not isinstance(prompt_tokens, bool):
                bucket["input"] += max(0, prompt_tokens)
            if isinstance(completion_tokens, int) and not isinstance(completion_tokens, bool):
                bucket["output"] += max(0, completion_tokens)
            cost = row.get("cost_usd")
            if (
                isinstance(cost, (int, float))
                and not isinstance(cost, bool)
                and 0 <= cost <= sys.float_info.max
            ):
                bucket["cost_usd"] += float(cost)
            bucket["calls"] += 1
    return periods


def today_cost(path: Path) -> float:
    """Soma o custo conhecido de hoje no fuso local."""
    return sum(data["cost_usd"] for data in summarize(path)["today"].values())
