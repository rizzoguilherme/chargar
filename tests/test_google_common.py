"""Base Google compartilhada: somente fakes, nenhum token real."""

import json

import pytest

from central_ia.calendar_google_tools import SCOPE
from central_ia.google_common import ALL_SCOPES, GoogleClient, google_id, load_credentials

CREDS = {
    "client_id": "fake.apps.googleusercontent.com",
    "client_secret": "fake",
    "refresh_token": "fake",
    "scope": " ".join(ALL_SCOPES),
}


def fake(replies):
    seen, it = [], iter(replies)

    def request(method, host, path, body, headers):
        seen.append((method, host, path, body, headers))
        status, data = next(it)
        return status, data if isinstance(data, bytes) else json.dumps(data).encode()

    return GoogleClient(CREDS, request=request), seen


def test_scopes_are_exact_and_include_calendar():
    assert len(ALL_SCOPES) == 6 and SCOPE in ALL_SCOPES
    assert not any(s.endswith(("gmail.modify", "mail.google.com/")) for s in ALL_SCOPES)


def test_call_refreshes_token_then_calls_with_bearer():
    client, seen = fake([(200, {"access_token": "fake-access"}), (200, {"ok": 1})])
    assert client.call("GET", "www.googleapis.com", "/x") == {"ok": 1}
    assert seen[0][:3] == ("POST", "oauth2.googleapis.com", "/token")
    assert seen[1][4]["Authorization"] == "Bearer fake-access"


def test_refused_token_asks_reauthorization_without_leak():
    client, _ = fake([(400, {"error": "invalid_grant"})])
    with pytest.raises(ValueError, match="autorizar novamente") as error:
        client.call("GET", "www.googleapis.com", "/x")
    assert "fake" not in str(error.value)


@pytest.mark.parametrize("write,word", [(True, "confira"), (False, "consultar")])
def test_server_error_message_depends_on_write(write, word):
    client, _ = fake([(200, {"access_token": "t"}), (503, {"error": "segredo-privado"})])
    with pytest.raises(ValueError, match=word) as error:
        client.call("POST", "www.googleapis.com", "/x", {}, write=write)
    assert "segredo-privado" not in str(error.value)


def test_client_error_reports_status_only():
    client, _ = fake([(200, {"access_token": "t"}), (403, {"error": "segredo-privado"})])
    with pytest.raises(ValueError, match="HTTP 403") as error:
        client.call("GET", "www.googleapis.com", "/x")
    assert "segredo-privado" not in str(error.value)


def test_repr_hides_credentials():
    assert "fake" not in repr(fake([])[0])


@pytest.mark.parametrize("value", ["", "a/b", "a b", "../x", "a" * 129, 3, None])
def test_google_id_rejects_unsafe(value):
    with pytest.raises(ValueError):
        google_id({"id": value}, "id")


def test_google_id_accepts_google_ids():
    assert google_id({"id": "1AbC_d-9"}, "id") == "1AbC_d-9"


def test_load_credentials_requires_scope(tmp_path):
    path = tmp_path / "t.json"
    path.write_text(json.dumps({**CREDS, "scope": SCOPE}), encoding="utf-8")
    assert load_credentials(str(path), ALL_SCOPES[1]) is None
    assert load_credentials(str(path), SCOPE) is not None


def test_load_credentials_unreadable(tmp_path):
    with pytest.raises(ValueError):
        load_credentials(str(tmp_path / "nao.json"), SCOPE)


def test_token_is_reused_until_expiry():
    client, seen = fake([(200, {"access_token": "a", "expires_in": 3600}), (200, {}), (200, {})])
    client.call("GET", "www.googleapis.com", "/x")
    client.call("GET", "www.googleapis.com", "/y")
    assert [c[1] for c in seen] == [
        "oauth2.googleapis.com",
        "www.googleapis.com",
        "www.googleapis.com",
    ]


def test_text_mode_returns_raw_text():
    client, _ = fake([(200, {"access_token": "a"}), (200, "olá".encode())])
    assert client.call("GET", "www.googleapis.com", "/x", text=True) == {"texto": "olá"}
