"""Gmail direto: somente fakes, nenhum email real."""

import base64
import json

import pytest

from central_ia.gmail_google_tools import GmailTools, load_gmail_tools
from central_ia.google_common import ALL_SCOPES, GoogleClient

CREDS = {"client_id": "c", "client_secret": "s", "refresh_token": "r"}


def tools(*replies):
    seen, it = [], iter(((200, {"access_token": "t", "expires_in": 3600}), *replies))

    def request(method, host, path, body, headers):
        seen.append((method, host, path, body))
        status, data = next(it)
        return status, json.dumps(data).encode()

    return GmailTools(GoogleClient(CREDS, request=request)), seen


def b64(text):
    return base64.urlsafe_b64encode(text.encode()).decode().rstrip("=")


def test_names_and_write_flags():
    from central_ia.write_gate import is_write_tool

    found = tools()[0].tools()
    assert set(found) == {"gmail_buscar", "gmail_ler", "gmail_enviar"}
    assert [n for n in found if is_write_tool(n)] == ["gmail_enviar"]


def test_search_lists_headers_only():
    t, seen = tools(
        (200, {"messages": [{"id": "m1"}]}),
        (
            200,
            {
                "id": "m1",
                "snippet": "oi",
                "payload": {
                    "headers": [{"name": "Subject", "value": "Olá"}, {"name": "X", "value": "no"}]
                },
            },
        ),
    )
    out = json.loads(t.search({"consulta": "from:a@b.com", "max": 3}))
    assert out == [{"id": "m1", "assunto": "Olá", "de": "", "data": "", "trecho": "oi"}]
    assert seen[1][2].startswith("/gmail/v1/users/me/messages?q=from%3Aa%40b.com&maxResults=3")


@pytest.mark.parametrize(
    "args",
    [
        {},
        {"consulta": 3},
        {"consulta": "x", "max": 0},
        {"consulta": "x", "max": 11},
        {"consulta": "x", "extra": 1},
    ],
)
def test_search_validates_before_network(args):
    t, seen = tools()
    with pytest.raises(ValueError):
        t.search(args)
    assert seen == []


def test_read_prefers_plain_text_and_caps():
    payload = {
        "headers": [{"name": "From", "value": "a@b.com"}, {"name": "Subject", "value": "S"}],
        "mimeType": "multipart/alternative",
        "parts": [
            {"mimeType": "text/html", "body": {"data": b64("<b>html</b>")}},
            {"mimeType": "text/plain", "body": {"data": b64("corpo " + "x" * 30000)}},
        ],
    }
    t, seen = tools((200, {"id": "m1", "payload": payload}))
    out = json.loads(t.read({"id": "m1"}))
    assert out["de"] == "a@b.com" and out["corpo"].startswith("corpo ")
    assert len(out["corpo"]) <= 20000 and "html" not in out["corpo"]
    assert seen[1][2] == "/gmail/v1/users/me/messages/m1?format=full"


def test_read_rejects_bad_id():
    with pytest.raises(ValueError):
        tools()[0].read({"id": "../x"})


def sent(t, seen, **extra):
    args = {"para": ["a@b.com"], "assunto": "Oi ação", "corpo": "texto", **extra}
    t.send(args)
    body = json.loads(seen[1][3])
    raw = base64.urlsafe_b64decode(body["raw"] + "==").decode()
    return seen[1], raw


def test_send_builds_plain_message_no_cc():
    t, seen = tools((200, {"id": "sent1"}))
    call, raw = sent(t, seen)
    assert call[:3] == ("POST", "www.googleapis.com", "/gmail/v1/users/me/messages/send")
    assert "To: a@b.com" in raw and "Cc" not in raw and "Bcc" not in raw
    assert "texto" in raw


def test_send_returns_id_without_leaking_token():
    t, _ = tools((200, {"id": "sent1"}))
    out = t.send({"para": ["a@b.com"], "assunto": "s", "corpo": "c"})
    assert "sent1" in out and "t" != out


@pytest.mark.parametrize(
    "change",
    [
        {"para": []},
        {"para": "a@b.com"},
        {"para": ["a@b.com"] * 6},
        {"para": ["a@b.com\nBcc: x@y.com"]},
        {"para": ["sem-arroba"]},
        {"para": ["a@b.com, c@d.com"]},
        {"assunto": ""},
        {"assunto": "a\r\nBcc: x@y.com"},
        {"assunto": "a" * 201},
        {"corpo": ""},
        {"corpo": "a" * 2001},
        {"anexo": "x"},
        {"cc": ["x@y.com"]},
    ],
)
def test_send_validates_before_network(change):
    t, seen = tools()
    args = {"para": ["a@b.com"], "assunto": "s", "corpo": "c", **change}
    with pytest.raises(ValueError):
        t.send(args)
    assert seen == []


def test_send_uncertain_on_5xx_tells_to_check():
    t, _ = tools((503, {}))
    with pytest.raises(ValueError, match="confira"):
        t.send({"para": ["a@b.com"], "assunto": "s", "corpo": "c"})


def test_loader(tmp_path):
    path = tmp_path / "t.json"
    path.write_text(json.dumps({**CREDS, "scope": " ".join(ALL_SCOPES)}), encoding="utf-8")
    assert set(load_gmail_tools(str(path))) == {"gmail_buscar", "gmail_ler", "gmail_enviar"}
    path.write_text(json.dumps({**CREDS, "scope": ALL_SCOPES[0]}), encoding="utf-8")
    assert load_gmail_tools(str(path)) == {}
    path.write_text(json.dumps({**CREDS, "scope": ALL_SCOPES[1]}), encoding="utf-8")
    assert set(load_gmail_tools(str(path))) == {"gmail_buscar", "gmail_ler"}
