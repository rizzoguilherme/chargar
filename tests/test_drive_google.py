"""Drive direto: somente fakes, nenhum arquivo real."""

import json
from urllib.parse import parse_qs, urlsplit

import pytest

from central_ia.drive_google_tools import DriveTools, load_drive_tools
from central_ia.google_common import ALL_SCOPES, GoogleClient
from central_ia.write_gate import is_write_tool

CREDS = {"client_id": "c", "client_secret": "s", "refresh_token": "r"}


def tools(*replies):
    seen, it = [], iter(((200, {"access_token": "t", "expires_in": 3600}), *replies))

    def request(method, host, path, body, headers):
        seen.append((method, host, path, body, headers))
        status, data = next(it)
        return status, data if isinstance(data, bytes) else json.dumps(data).encode()

    return DriveTools(GoogleClient(CREDS, request=request)), seen


def test_names_and_write_flags():
    found = tools()[0].tools()
    assert set(found) == {
        "drive_buscar",
        "drive_ler",
        "drive_criar",
        "drive_atualizar",
        "drive_apagar",
        "drive_compartilhar",
    }
    assert {n for n in found if is_write_tool(n)} == {
        "drive_criar",
        "drive_atualizar",
        "drive_apagar",
        "drive_compartilhar",
    }


def test_search_escapes_quotes_and_excludes_trash():
    t, seen = tools((200, {"files": [{"id": "f1", "name": "n", "mimeType": "text/plain"}]}))
    out = json.loads(t.search({"consulta": "o'brien \\ x"}))
    assert out[0]["id"] == "f1"
    q = parse_qs(urlsplit(seen[1][2]).query)["q"][0]
    assert q == "name contains 'o\\'brien \\\\ x' and trashed = false"


@pytest.mark.parametrize(
    "args",
    [
        {},
        {"consulta": ""},
        {"consulta": "x", "max": 0},
        {"consulta": "x", "max": 21},
        {"consulta": "x", "y": 1},
    ],
)
def test_search_validates(args):
    t, seen = tools()
    with pytest.raises(ValueError):
        t.search(args)
    assert seen == []


def test_read_exports_google_doc_as_text():
    t, seen = tools((200, {"mimeType": "application/vnd.google-apps.document"}), (200, b"conteudo"))
    assert json.loads(t.read({"arquivo_id": "f1"}))["texto"] == "conteudo"
    assert "/files/f1/export" in seen[2][2] and "text%2Fplain" in seen[2][2]


def test_read_downloads_plain_text_and_caps():
    t, seen = tools((200, {"mimeType": "text/plain", "size": "10"}), (200, ("a" * 30000).encode()))
    assert len(json.loads(t.read({"arquivo_id": "f1"}))["texto"]) == 20000
    assert "alt=media" in seen[2][2]


@pytest.mark.parametrize(
    "meta", [{"mimeType": "image/png", "size": "5"}, {"mimeType": "text/plain", "size": "99999999"}]
)
def test_read_refuses_binary_or_huge(meta):
    t, seen = tools((200, meta))
    with pytest.raises(ValueError):
        t.read({"arquivo_id": "f1"})
    assert len(seen) == 2


def test_create_multipart_text_plain_in_root():
    t, seen = tools((200, {"id": "new1"}))
    out = t.create({"nome": "nota.txt", "conteudo": "olá"})
    method, host, path, body, headers = seen[1]
    assert (method, host) == ("POST", "www.googleapis.com")
    assert path == "/upload/drive/v3/files?uploadType=multipart"
    assert headers["Content-Type"].startswith("multipart/related; boundary=")
    assert b'"name": "nota.txt"' in body and "olá".encode() in body and b"parents" not in body
    assert "new1" in out


@pytest.mark.parametrize(
    "args",
    [
        {"nome": "", "conteudo": "x"},
        {"nome": "a/b", "conteudo": "x"},
        {"nome": "a", "conteudo": "x" * 2001},
        {"nome": "a"},
        {"nome": "a", "conteudo": "x", "pasta": "p"},
    ],
)
def test_create_validates(args):
    t, seen = tools()
    with pytest.raises(ValueError):
        t.create(args)
    assert seen == []


def test_update_rename_only_is_metadata_patch():
    t, seen = tools((200, {"id": "f1"}))
    t.update({"arquivo_id": "f1", "nome": "novo.txt"})
    assert seen[1][0] == "PATCH" and seen[1][2] == "/drive/v3/files/f1"
    assert json.loads(seen[1][3]) == {"name": "novo.txt"}


def test_update_content_is_multipart_patch():
    t, seen = tools((200, {"id": "f1"}))
    t.update({"arquivo_id": "f1", "conteudo": "novo"})
    assert seen[1][0] == "PATCH"
    assert seen[1][2] == "/upload/drive/v3/files/f1?uploadType=multipart"
    assert b"novo" in seen[1][3]


@pytest.mark.parametrize(
    "args", [{"arquivo_id": "f1"}, {"arquivo_id": "../x", "nome": "a"}, {"nome": "a"}]
)
def test_update_validates(args):
    t, seen = tools()
    with pytest.raises(ValueError):
        t.update(args)
    assert seen == []


def test_trash_only_sets_trashed_never_deletes():
    t, seen = tools((200, {"id": "f1"}))
    t.trash({"arquivo_id": "f1"})
    assert seen[1][0] == "PATCH" and json.loads(seen[1][3]) == {"trashed": True}
    assert not any(c[0] == "DELETE" for c in seen)


def test_share_user_with_role_no_notification():
    t, seen = tools((200, {"id": "perm1"}))
    t.share({"arquivo_id": "f1", "email": "z@y.com", "papel": "reader"})
    method, host, path, body, _ = seen[1]
    assert (method, path) == ("POST", "/drive/v3/files/f1/permissions?sendNotificationEmail=false")
    assert json.loads(body) == {"type": "user", "role": "reader", "emailAddress": "z@y.com"}


@pytest.mark.parametrize(
    "change",
    [
        {"papel": "owner"},
        {"papel": "organizer"},
        {"email": "anyone"},
        {"email": "a@b.com\nx"},
        {"type": "anyone"},
        {"arquivo_id": "a b"},
    ],
)
def test_share_validates(change):
    t, seen = tools()
    args = {"arquivo_id": "f1", "email": "z@y.com", "papel": "reader", **change}
    with pytest.raises(ValueError):
        t.share(args)
    assert seen == []


def test_loader(tmp_path):
    path = tmp_path / "t.json"
    path.write_text(json.dumps({**CREDS, "scope": " ".join(ALL_SCOPES)}), encoding="utf-8")
    assert len(load_drive_tools(str(path))) == 6
    path.write_text(json.dumps({**CREDS, "scope": ALL_SCOPES[0]}), encoding="utf-8")
    assert load_drive_tools(str(path)) == {}
