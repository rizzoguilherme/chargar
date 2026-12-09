"""Consentimento OAuth local, sem abrir navegador ou falar com Google."""

import json
from io import BytesIO
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import pytest

from central_ia.calendar_google_auth import (
    authorization_url,
    read_client,
    save_credentials,
    validate_callback,
)
from central_ia.google_common import ALL_SCOPES

SCOPE = " ".join(ALL_SCOPES)


def test_authorization_is_pkce_loopback_all_owner_scopes():
    url = authorization_url(
        "fake-client", "http://127.0.0.1:12345/oauth2callback", "state", "verifier"
    )
    assert urlsplit(url).netloc == "accounts.google.com"
    params = parse_qs(urlsplit(url).query)
    assert params["scope"] == [SCOPE]
    assert params["code_challenge_method"] == ["S256"]
    assert params["access_type"] == ["offline"]
    assert params["state"] == ["state"]
    assert params["code_challenge"] != ["verifier"]
    assert "client_secret" not in params


@pytest.mark.parametrize(
    "path",
    [
        "/oauth2callback?state=other&code=private",
        "/other?state=good&code=private",
        "/oauth2callback?state=good&error=access_denied",
        "/oauth2callback?state=good&code=a&code=b",
        "/oauth2callback?state=%C3%A9&code=private",
    ],
)
def test_callback_rejects_invalid_state_path_denial_and_duplicates(path):
    with pytest.raises(ValueError) as err:
        validate_callback(path, "good")
    assert "private" not in str(err.value)


def test_callback_accepts_exact_state():
    assert validate_callback("/oauth2callback?state=good&code=code-value", "good") == "code-value"


def test_client_requires_desktop_and_never_returns_endpoints(tmp_path):
    path = tmp_path / "client.json"
    path.write_text(
        json.dumps(
            {
                "installed": {
                    "client_id": "fake",
                    "client_secret": "fake",
                    "token_uri": "https://evil.invalid",
                }
            }
        ),
        encoding="utf-8",
    )
    assert read_client(path) == {"client_id": "fake", "client_secret": "fake"}
    path.write_text(json.dumps({"web": {"client_id": "fake"}}), encoding="utf-8")
    with pytest.raises(ValueError, match="Desktop"):
        read_client(path)


def test_save_never_overwrites_and_rejects_repo_path(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    with pytest.raises(ValueError, match="fora"):
        save_credentials(repo / "secret.json", {"refresh_token": "fake"}, repo)
    path = tmp_path / "private" / "token.json"
    save_credentials(path, {"refresh_token": "fake"}, repo)
    with pytest.raises(FileExistsError):
        save_credentials(path, {"refresh_token": "different"}, repo)
    assert json.loads(path.read_text(encoding="utf-8")) == {"refresh_token": "fake"}


def test_full_loopback_exchange_saves_refresh_only_without_logging_secrets(tmp_path, caplog):
    from central_ia.calendar_google_auth import authorize

    client = tmp_path / "client.json"
    client.write_text(
        json.dumps({"installed": {"client_id": "fake-client", "client_secret": "client-private"}}),
        encoding="utf-8",
    )
    target = tmp_path / "private" / "token.json"
    seen = []

    class FakeServer:
        server_port = 12345

        def __init__(self, address, handler):
            assert address == ("127.0.0.1", 0)
            self.handler = handler

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def handle_request(self):
            handler = object.__new__(self.handler)
            handler.path = "/oauth2callback?state=good-state&code=private-code"
            handler.wfile = BytesIO()
            handler.send_response = lambda status: seen.append(status)
            handler.send_header = lambda *args: None
            handler.end_headers = lambda: None
            handler.do_GET()

    def request(host, path, body, headers):
        assert host == "oauth2.googleapis.com" and path == "/token"
        params = parse_qs(body.decode())
        assert params["code_verifier"] == ["private-verifier"]
        assert params["redirect_uri"] == ["http://127.0.0.1:12345/oauth2callback"]
        return 200, json.dumps(
            {
                "refresh_token": "refresh-private",
                "access_token": "access-private",
                "scope": " ".join(reversed(ALL_SCOPES)),
            }
        ).encode()

    with (
        patch("central_ia.calendar_google_auth.HTTPServer", FakeServer),
        patch("central_ia.calendar_google_auth.google_request", request),
        patch(
            "central_ia.calendar_google_auth.secrets.token_urlsafe",
            side_effect=["private-verifier", "good-state"],
        ),
    ):
        authorize(client, target, tmp_path / "repo")
    data = json.loads(target.read_text(encoding="utf-8"))
    assert set(data) == {"client_id", "client_secret", "refresh_token", "scope"}
    assert data["scope"] == SCOPE
    assert seen == [200]
    assert not any(
        value in caplog.text
        for value in [
            "private-code",
            "private-verifier",
            "refresh-private",
            "access-private",
            "client-private",
        ]
    )
