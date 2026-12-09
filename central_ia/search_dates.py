"""Intervalos de busca por dia civil de São Paulo, com fim inclusivo na entrada."""

from datetime import date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo


DATE_PROPERTIES = {
    "data_inicio": {
        "type": "string",
        "format": "date",
        "description": "Dia YYYY-MM-DD em America/Sao_Paulo. Sem data_fim, busca só esse dia.",
    },
    "data_fim": {
        "type": "string",
        "format": "date",
        "description": "Último dia YYYY-MM-DD, inclusive; exige data_inicio.",
    },
    "tipo_data": {
        "type": "string",
        "enum": ["criacao", "alteracao"],
        "default": "alteracao",
        "description": "Metadado da página/nota; não é uma data citada no conteúdo.",
    },
}


def search_interval(arguments: dict[str, Any]) -> tuple[datetime, datetime, str] | None:
    """Valida datas e devolve início inclusivo, fim exclusivo e tipo de metadado."""
    kind = arguments.get("tipo_data", "alteracao")
    if kind not in ("criacao", "alteracao"):
        raise ValueError("tipo_data deve ser criacao ou alteracao")
    if "data_inicio" not in arguments:
        if "data_fim" in arguments:
            raise ValueError("data_fim exige data_inicio")
        return None
    days = []
    for value in (arguments["data_inicio"], arguments.get("data_fim", arguments["data_inicio"])):
        if not isinstance(value, str) or len(value) != 10:
            raise ValueError("data deve estar no formato YYYY-MM-DD")
        try:
            day = date.fromisoformat(value)
        except ValueError:
            raise ValueError("data inválida; use YYYY-MM-DD") from None
        if day.isoformat() != value:
            raise ValueError("data deve estar no formato YYYY-MM-DD")
        days.append(day)
    if days[1] < days[0] or days[1] == date.max:
        raise ValueError("intervalo de datas inválido")
    zone = ZoneInfo("America/Sao_Paulo")
    start = datetime.combine(days[0], time.min, zone)
    end = datetime.combine(days[1] + timedelta(days=1), time.min, zone)
    return start, end, kind
