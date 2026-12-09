"""Google Agenda direto: somente fakes, nenhum token ou evento real."""

import json
from unittest.mock import patch

import pytest

from central_ia.calendar_google_tools import GoogleCalendarTools, load_google_calendar_tools

ARGS = {
    "titulo": "Exercício",
    "inicio": "2026-11-12T09:00:00-03:00",
    "fim": "2026-11-12T10:00:00-03:00",
}
CREDS = {
    "client_id": "fake.apps.googleusercontent.com",
    "client_secret": "fake",
    "refresh_token": "fake",
    "scope": "https://www.googleapis.com/auth/calendar.events.owned",
}


def _tools(responses=None):
    seen = []
    replies = iter(responses or [(200, {"access_token": "fake-access"}), (200, {"id": "fake-id"})])

    def request(host, path, body, headers):
        seen.append((host, path, body, headers))
        status, data = next(replies)
        return status, json.dumps(data).encode()

    return GoogleCalendarTools(CREDS, request=request), seen


def test_create_fixed_primary_no_guests_and_popup():
    tools, seen = _tools()
    text = tools.create_event({**ARGS, "lembrete_minutos": 15})
    assert "criado" in text.lower()
    assert seen[0][0:2] == ("oauth2.googleapis.com", "/token")
    assert seen[1][0:2] == (
        "www.googleapis.com",
        "/calendar/v3/calendars/primary/events?sendUpdates=none",
    )
    event = json.loads(seen[1][2])
    assert event["start"] == {"dateTime": ARGS["inicio"]}
    assert event["reminders"] == {
        "useDefault": False,
        "overrides": [{"method": "popup", "minutes": 15}],
    }
    assert "attendees" not in event
    assert len(event["id"]) == 64
    assert "fake-access" not in text


@pytest.mark.parametrize(
    "change",
    [
        {"titulo": ""},
        {"titulo": "a" * 201},
        {"titulo": 3},
        {"inicio": "2026-11-12T09:00:00"},
        {"inicio": "2026-11-12"},
        {"fim": "2026-11-12T08:00:00-03:00"},
        {"fim": ARGS["inicio"]},
        {"lembrete_minutos": True},
        {"lembrete_minutos": -1},
        {"lembrete_minutos": 40321},
        {"descricao": "x" * 4001},
        {"calendar_id": "outro"},
        {"attendees": []},
    ],
)
def test_invalid_input_does_not_refresh_or_write(change):
    tools, seen = _tools()
    with pytest.raises((ValueError, TypeError)):
        tools.create_event({**ARGS, **change})
    assert seen == []


def test_event_id_stable_for_same_normalized_content():
    tools, seen = _tools()
    tools.create_event(ARGS)
    first = json.loads(seen[1][2])["id"]
    tools, seen = _tools()
    tools.create_event(dict(reversed(list(ARGS.items()))))
    assert json.loads(seen[1][2])["id"] == first


def test_all_day_uses_dates_with_exclusive_end():
    tools, seen = _tools()
    tools.create_event({"titulo": "Prazo", "inicio": "2026-11-12", "fim": "2026-11-13"})
    event = json.loads(seen[1][2])
    assert event["start"] == {"date": "2026-11-12"}
    assert event["end"] == {"date": "2026-11-13"}


def test_mixed_all_day_and_datetime_rejected_before_network():
    tools, seen = _tools()
    with pytest.raises(ValueError):
        tools.create_event({**ARGS, "inicio": "2026-11-12"})
    assert not seen


def test_conflict_does_not_claim_created_or_retry():
    tools, seen = _tools([(200, {"access_token": "fake"}), (409, {"private": "sensitive"})])
    with pytest.raises(ValueError, match="já existe") as err:
        tools.create_event(ARGS)
    assert "sensitive" not in str(err.value)
    assert len(seen) == 2


def test_uncertain_write_never_retries_or_leaks():
    tools, seen = _tools()
    original = tools._request

    def fail(host, path, body, headers):
        if host == "www.googleapis.com":
            raise OSError("secret bearer fake")
        return original(host, path, body, headers)

    tools._request = fail
    with pytest.raises(ValueError, match="não foi possível confirmar") as err:
        tools.create_event(ARGS)
    assert "secret" not in str(err.value)
    assert len(seen) == 1


def test_refresh_rejected_no_event_and_no_secret():
    tools, seen = _tools([(400, {"error": "invalid_grant", "secret": "fake"})])
    with pytest.raises(ValueError, match="autorizar") as err:
        tools.create_event(ARGS)
    assert "fake" not in str(err.value)
    assert len(seen) == 1


def test_loader_requires_valid_owned_credentials(tmp_path):
    path = tmp_path / "token.json"
    path.write_text(json.dumps(CREDS), encoding="utf-8")
    tools = load_google_calendar_tools(str(path))
    assert set(tools) == {"agenda_criar_evento"}
    assert "fake" not in repr(tools["agenda_criar_evento"].handler.__self__)
    from central_ia.google_common import ALL_SCOPES

    path.write_text(json.dumps({**CREDS, "scope": " ".join(ALL_SCOPES)}), encoding="utf-8")
    assert set(load_google_calendar_tools(str(path))) == {"agenda_criar_evento"}
    path.write_text(json.dumps({**CREDS, "scope": "openid"}), encoding="utf-8")
    with pytest.raises(ValueError, match="escopo"):
        load_google_calendar_tools(str(path))


def test_optional_module_only_when_configured(tmp_path):
    from central_ia.mcp_http_server import _optional_modules

    with patch("central_ia.mcp_http_server.sys.platform", "linux"):
        assert "agenda_criar_evento" not in _optional_modules({})
        path = tmp_path / "token.json"
        path.write_text(json.dumps(CREDS), encoding="utf-8")
        assert "agenda_criar_evento" in _optional_modules({"GOOGLE_CALENDAR_TOKEN_FILE": str(path)})
