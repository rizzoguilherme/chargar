"""Ferramenta MCP da agenda (Google Agenda por iCal secreto), só leitura, para o servidor do PC.

O endereço secreto no formato iCal (Configurações da agenda > Integrar agenda) fica num arquivo
(`CALENDAR_ICS_FILE`): quem tem o endereço lê a agenda, então ele nunca vai para log nem erro.
Limites conhecidos: recorrência só DAILY, WEEKLY (com BYDAY), MONTHLY e YEARLY; exceções
(`EXDATE`) respeitadas, mas ocorrências alteradas (`RECURRENCE-ID`) são ignoradas; um `TZID` que
o sistema não conhece é lido como horário local do PC.
"""

from __future__ import annotations

import http.client
import re
import time
from datetime import date, datetime, time as day_time, timedelta, timezone
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from central_ia.mcp_http_server import Tool

_MAX_DAYS = 31
_MAX_LINES = 40
_MAX_BYTES = 5_000_000
_CACHE_SECONDS = 300
_WEEKDAYS = {"MO": 0, "TU": 1, "WE": 2, "TH": 3, "FR": 4, "SA": 5, "SU": 6}

Fetch = Callable[[], str]


def _local(value: str, params: dict[str, str]) -> tuple[datetime, bool]:
    """Converte um DTSTART/DTEND em horário local do PC; o segundo valor marca dia inteiro."""
    if len(value) == 8:
        return datetime.combine(
            date(int(value[:4]), int(value[4:6]), int(value[6:])), day_time()
        ).astimezone(), True
    moment = datetime.strptime(value.rstrip("Z"), "%Y%m%dT%H%M%S")
    if value.endswith("Z"):
        return moment.replace(tzinfo=timezone.utc).astimezone(), False
    try:
        return moment.replace(tzinfo=ZoneInfo(params.get("TZID", ""))).astimezone(), False
    except (ZoneInfoNotFoundError, ValueError):
        return moment.astimezone(), False


def _events(text: str) -> list[dict[str, Any]]:
    """Lê os VEVENT do iCal: cada um vira um dicionário de campos já separados dos parâmetros."""
    lines = re.sub(r"\r?\n[ \t]", "", text).splitlines()
    events: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None
    for line in lines:
        if line == "BEGIN:VEVENT":
            current = {"EXDATE": []}
        elif line == "END:VEVENT" and current is not None:
            events.append(current)
            current = None
        elif current is not None and ":" in line:
            head, value = line.split(":", 1)
            name, *raw = head.split(";")
            params = dict(p.split("=", 1) for p in raw if "=" in p)
            if name == "EXDATE":
                current["EXDATE"] += [(v, params) for v in value.split(",")]
            else:
                current[name] = (value, params)
    return events


def _occurrences(event: dict[str, Any], start: datetime, end: datetime) -> list[datetime]:
    """Inícios do evento dentro da janela, expandindo a recorrência suportada."""
    first, _ = _local(*event["DTSTART"])
    rule = (
        dict(p.split("=", 1) for p in event["RRULE"][0].split(";") if "=" in p)
        if "RRULE" in event
        else None
    )
    if rule is None:
        return [first] if start <= first < end else []
    freq, interval = rule.get("FREQ", ""), min(max(int(rule.get("INTERVAL", "1")), 1), 1000)
    until = _local(rule["UNTIL"], {})[0] if "UNTIL" in rule else None
    count = int(rule["COUNT"]) if "COUNT" in rule else None
    if freq not in {"DAILY", "WEEKLY", "MONTHLY", "YEARLY"}:
        return [first] if start <= first < end else []
    days = (
        [_WEEKDAYS[d[-2:]] for d in rule["BYDAY"].split(",")]
        if "BYDAY" in rule
        else [first.weekday()]
    )
    skipped = {_local(v, p)[0] for v, p in event["EXDATE"]}
    found: list[datetime] = []
    produced, step = 0, 0
    while step < 5000:
        candidates = _period(first, freq, interval, step, days)
        step += 1
        for moment in candidates:
            if moment < first:
                continue
            if (until and moment > until) or (count is not None and produced >= count):
                return found
            produced += 1
            if moment >= end:
                return found
            if moment >= start and moment not in skipped:
                found.append(moment)
        if candidates and candidates[0] >= end:
            return found
    return found


def _period(
    first: datetime, freq: str, interval: int, step: int, days: list[int]
) -> list[datetime]:
    """Ocorrências do período número `step` da regra, em ordem."""
    if freq == "DAILY":
        return [first + timedelta(days=interval * step)]
    if freq == "WEEKLY":
        monday = first - timedelta(days=first.weekday()) + timedelta(weeks=interval * step)
        return [monday + timedelta(days=d) for d in sorted(days)]
    if freq == "MONTHLY":
        month = first.month - 1 + interval * step
        year, month = first.year + month // 12, month % 12 + 1
    else:
        year, month = first.year + interval * step, first.month
    try:
        return [first.replace(year=year, month=month)]
    except ValueError:
        return []


class CalendarTools:
    """`agenda_proximos`: eventos dos próximos dias."""

    def __init__(self, fetch: Fetch, clock: Callable[[], datetime] | None = None) -> None:
        """`fetch` devolve o texto iCal; `clock` existe para testes."""
        self._fetch = fetch
        self._clock = clock or (lambda: datetime.now().astimezone())
        self._cache: tuple[float, str] | None = None

    def tools(self) -> dict[str, Tool]:
        """A ferramenta, no formato do servidor de referência."""
        return {
            "agenda_proximos": Tool(
                "agenda_proximos",
                "Eventos da agenda nos próximos N dias (padrão 7, máximo 31), em ordem.",
                {"type": "object", "properties": {"dias": {"type": "integer"}}},
                self.upcoming,
            )
        }

    def upcoming(self, arguments: dict[str, Any]) -> str:
        """Uma linha por evento: data, horário e título."""
        days = arguments.get("dias", 7)
        if isinstance(days, bool) or not isinstance(days, int) or not 1 <= days <= _MAX_DAYS:
            raise ValueError("dias deve ser de 1 a 31")
        now = self._clock()
        midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
        rows: list[tuple[datetime, str]] = []
        for event in _events(self._text()):
            if "DTSTART" not in event or event.get("STATUS", ("", {}))[0] == "CANCELLED":
                continue
            try:
                _, all_day = _local(*event["DTSTART"])
                title = event.get("SUMMARY", ("(sem título)", {}))[0].replace("\\,", ",")
                moments = _occurrences(event, midnight, midnight + timedelta(days=days))
            except (ValueError, KeyError, OverflowError):
                continue  # um evento malformado não derruba a lista inteira
            for moment in moments:
                when = "dia inteiro" if all_day else moment.strftime("%H:%M")
                rows.append((moment, f"{moment:%d/%m} {when} {title}"))
        rows.sort(key=lambda row: row[0])
        return "\n".join(line for _, line in rows[:_MAX_LINES]) or "nenhum evento no período"

    def _text(self) -> str:
        now = time.monotonic()
        if self._cache is None or self._cache[0] < now:
            self._cache = (now + _CACHE_SECONDS, self._fetch())
        return self._cache[1]


def _https_fetch(url: str) -> Fetch:
    """Baixa o iCal por HTTPS, com limite de tamanho; erros não revelam o endereço."""
    parts = urlsplit(url)

    def fetch() -> str:
        connection = http.client.HTTPSConnection(parts.netloc, timeout=20)
        try:
            connection.request("GET", parts.path + (f"?{parts.query}" if parts.query else ""))
            response = connection.getresponse()
            if response.status != 200:
                raise ValueError(f"agenda respondeu {response.status}")
            return response.read(_MAX_BYTES).decode("utf-8", errors="replace")
        except (http.client.HTTPException, OSError):
            raise ValueError("falha de rede com a agenda") from None
        finally:
            connection.close()

    return fetch


def load_calendar_tools(url_file: str) -> dict[str, Tool]:
    """Lê o endereço iCal do arquivo (só HTTPS) e devolve a ferramenta."""
    try:
        url = Path(url_file).read_text(encoding="utf-8").strip()
    except (OSError, UnicodeError):
        raise ValueError("não foi possível ler o arquivo do endereço da agenda") from None
    parts = urlsplit(url)
    if parts.scheme != "https" or not parts.hostname or parts.username or parts.password:
        raise ValueError("endereço da agenda deve ser https")
    return CalendarTools(_https_fetch(url)).tools()
