"""Criação direta no Google Agenda; credenciais locais e aprovação pelo gate do Chargar."""

from __future__ import annotations

import hashlib
import http.client
import json
import re
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlencode

from central_ia.mcp_http_server import Tool

SCOPE = "https://www.googleapis.com/auth/calendar.events.owned"
_MAX_RESPONSE = 1_000_000
_RFC3339 = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|[+-]\d{2}:\d{2})\Z")
Request = Callable[[str, str, bytes, dict[str, str]], tuple[int, bytes]]


def google_request(host: str, path: str, body: bytes, headers: dict[str, str]) -> tuple[int, bytes]:
    """POST HTTPS sem redirect ou retry; somente hosts Google definidos pelo código."""
    if host not in {"oauth2.googleapis.com", "www.googleapis.com"}:
        raise ValueError("destino Google inválido")
    connection = http.client.HTTPSConnection(host, timeout=20)
    try:
        connection.request("POST", path, body, headers)
        response = connection.getresponse()
        raw = response.read(_MAX_RESPONSE + 1)
        if len(raw) > _MAX_RESPONSE:
            raise ValueError("resposta Google excede o limite")
        return response.status, raw
    finally:
        connection.close()


def google_json(raw: bytes) -> dict[str, Any]:
    """Decodifica resposta sem incorporar conteúdo privado ao erro."""
    try:
        data = json.loads(raw)
    except (ValueError, UnicodeError):
        raise ValueError("resposta Google inválida") from None
    if not isinstance(data, dict):
        raise ValueError("resposta Google inválida")
    return data


def _text(arguments: dict[str, Any], name: str, limit: int, required: bool = False) -> str:
    value = arguments.get(name, "")
    if not isinstance(value, str) or len(value) > limit or (required and not value.strip()):
        raise ValueError(f"{name} deve ser texto de até {limit} caracteres")
    if any(ord(c) < 32 and c not in "\n\t" for c in value):
        raise ValueError(f"{name} contém caractere de controle")
    return value.strip()


def _moment(arguments: dict[str, Any], name: str) -> date | datetime:
    value = arguments.get(name)
    if isinstance(value, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        try:
            return date.fromisoformat(value)
        except ValueError:
            raise ValueError(f"{name} inválido") from None
    if not isinstance(value, str) or not _RFC3339.fullmatch(value):
        raise ValueError(
            f"{name} deve ser data/hora ISO com fuso, por exemplo 2026-11-12T09:00:00-03:00"
        )
    try:
        result = datetime.fromisoformat(value)
    except ValueError:
        raise ValueError(f"{name} inválido") from None
    if result.utcoffset() is None:
        raise ValueError(f"{name} exige fuso")
    return result


class GoogleCalendarTools:
    """Cria somente na agenda principal do dono; não aceita convidados ou outro calendário."""

    def __init__(self, credentials: dict[str, str], request: Request = google_request) -> None:
        """Guarda credenciais privadas fora de repr e injeta transporte para testes."""
        self._credentials = dict(credentials)
        self._request = request

    def __repr__(self) -> str:
        """Nunca mostra credenciais."""
        return "GoogleCalendarTools()"

    def tools(self) -> dict[str, Tool]:
        """Anuncia criação com aprovação; datas de dia inteiro ou horários com fuso."""
        return {
            "agenda_criar_evento": Tool(
                "agenda_criar_evento",
                "Cria evento na agenda principal Google do dono, após aprovação no cartão. "
                "inicio/fim ISO com fuso, ou ambos YYYY-MM-DD para dia inteiro (fim exclusivo). "
                "Não invente horário. Prazo sem hora pode ser dia inteiro. Lembrete opcional em minutos (popup). "
                "Sem convidados. Conteúdo idêntico no mesmo horário não é duplicado.",
                {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["titulo", "inicio", "fim"],
                    "properties": {
                        "titulo": {"type": "string", "maxLength": 200},
                        "inicio": {"type": "string"},
                        "fim": {"type": "string"},
                        "descricao": {"type": "string", "maxLength": 4000},
                        "lembrete_minutos": {"type": "integer", "minimum": 0, "maximum": 40320},
                    },
                },
                self.create_event,
            )
        }

    def create_event(self, arguments: dict[str, Any]) -> str:
        """Valida antes de rede; IDs determinísticos evitam duplicata em nova tentativa manual."""
        if not isinstance(arguments, dict) or set(arguments) - {
            "titulo",
            "inicio",
            "fim",
            "descricao",
            "lembrete_minutos",
        }:
            raise ValueError("argumentos de agendamento inválidos")
        title = _text(arguments, "titulo", 200, required=True)
        description = _text(arguments, "descricao", 4000)
        start, end = _moment(arguments, "inicio"), _moment(arguments, "fim")
        if type(start) is not type(end):
            raise ValueError("inicio e fim devem ser ambos datas ou ambos horários com fuso")
        if end <= start:
            raise ValueError("fim deve ser posterior ao inicio")
        key = "dateTime" if isinstance(start, datetime) else "date"
        event: dict[str, Any] = {
            "summary": title,
            "description": description,
            "start": {key: start.isoformat()},
            "end": {key: end.isoformat()},
        }
        if "lembrete_minutos" in arguments:
            minutes = arguments["lembrete_minutos"]
            if (
                isinstance(minutes, bool)
                or not isinstance(minutes, int)
                or not 0 <= minutes <= 40320
            ):
                raise ValueError("lembrete_minutos deve ser inteiro de 0 a 40320")
            event["reminders"] = {
                "useDefault": False,
                "overrides": [{"method": "popup", "minutes": minutes}],
            }
        # Mesmo instante com outro offset deve continuar sendo o mesmo pedido.
        identity = {
            **event,
            "start": (
                start.astimezone(timezone.utc) if isinstance(start, datetime) else start
            ).isoformat(),
            "end": (end.astimezone(timezone.utc) if isinstance(end, datetime) else end).isoformat(),
        }
        event["id"] = hashlib.sha256(
            json.dumps(identity, sort_keys=True, ensure_ascii=False).encode()
        ).hexdigest()
        access = self._access_token()
        try:
            status, raw = self._request(
                "www.googleapis.com",
                "/calendar/v3/calendars/primary/events?sendUpdates=none",
                json.dumps(event, ensure_ascii=False).encode(),
                {"Authorization": f"Bearer {access}", "Content-Type": "application/json"},
            )
            if status == 409:
                raise ValueError("evento já existe para este conteúdo e horário; consulte a agenda")
            if status >= 500:
                raise OSError("resultado incerto")
            if status not in {200, 201}:
                raise ValueError(
                    f"Google Agenda recusou a gravação (HTTP {status}); não foi declarada criação"
                )
            try:
                data = google_json(raw)
            except ValueError:
                raise OSError("resultado incerto") from None
            if not isinstance(data.get("id"), str) or not data["id"]:
                raise OSError("resultado incerto")
        except (OSError, http.client.HTTPException):
            raise ValueError(
                "não foi possível confirmar a gravação no Google; confira a agenda antes de repetir. "
                f"Identificador do pedido: {event['id']}"
            ) from None
        return f"evento criado no Google Agenda: {event['id']}"

    def _access_token(self) -> str:
        try:
            status, raw = self._request(
                "oauth2.googleapis.com",
                "/token",
                urlencode(
                    {
                        "client_id": self._credentials["client_id"],
                        "client_secret": self._credentials["client_secret"],
                        "refresh_token": self._credentials["refresh_token"],
                        "grant_type": "refresh_token",
                    }
                ).encode(),
                {"Content-Type": "application/x-www-form-urlencoded"},
            )
            if status != 200:
                raise ValueError("é necessário autorizar novamente o Google Agenda")
            data = google_json(raw)
            token = data.get("access_token")
            if not isinstance(token, str) or not token or "\r" in token or "\n" in token:
                raise ValueError("resposta de autorização Google inválida")
            return token
        except (OSError, http.client.HTTPException):
            raise ValueError("falha ao autorizar Google Agenda; nenhum evento enviado") from None


def load_google_calendar_tools(token_file: str) -> dict[str, Tool]:
    """Carrega token OAuth do dono; arquivo ausente/inválido nunca vira ferramenta funcional."""
    try:
        raw = Path(token_file).read_bytes()
        if len(raw) > 16384:
            raise ValueError("arquivo excede limite")
        data = google_json(raw)
    except (OSError, ValueError):
        raise ValueError("não foi possível ler credenciais do Google Agenda") from None
    for key in ("client_id", "client_secret", "refresh_token"):
        if not isinstance(data.get(key), str) or not data[key].strip() or len(data[key]) > 4096:
            raise ValueError("credenciais do Google Agenda incompletas")
    scope = data.get("scope")
    if not isinstance(scope, str) or SCOPE not in scope.split():
        raise ValueError("credenciais do Google Agenda exigem escopo calendar.events.owned")
    return GoogleCalendarTools(
        {key: data[key] for key in ("client_id", "client_secret", "refresh_token", "scope")}
    ).tools()
