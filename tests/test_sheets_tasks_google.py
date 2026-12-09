"""Planilhas e Tarefas Google: somente fakes."""

import json
from urllib.parse import unquote

import pytest

from central_ia.google_common import ALL_SCOPES, GoogleClient
from central_ia.sheets_google_tools import SheetsTools, load_sheets_tools
from central_ia.tasks_google_tools import TasksTools, load_tasks_tools
from central_ia.write_gate import is_write_tool

CREDS = {"client_id": "c", "client_secret": "s", "refresh_token": "r"}


def client(*replies):
    seen, it = [], iter(((200, {"access_token": "t", "expires_in": 3600}), *replies))

    def request(method, host, path, body, headers):
        seen.append((method, host, path, body))
        status, data = next(it)
        return status, json.dumps(data).encode()

    return GoogleClient(CREDS, request=request), seen


def test_sheets_names_and_flags():
    found = SheetsTools(client()[0]).tools()
    assert set(found) == {"planilha_google_ler", "planilha_google_atualizar"}
    assert [n for n in found if is_write_tool(n)] == ["planilha_google_atualizar"]


def test_sheets_read_uses_sheets_host_and_quotes_range():
    c, seen = client((200, {"values": [["a", "1"]]}))
    out = json.loads(SheetsTools(c).read({"planilha_id": "s1", "intervalo": "Aba1!A1:B2"}))
    assert out == {"intervalo": "Aba1!A1:B2", "valores": [["a", "1"]]}
    assert seen[1][1] == "sheets.googleapis.com"
    assert unquote(seen[1][2]) == "/v4/spreadsheets/s1/values/Aba1!A1:B2"


def test_sheets_update_put_raw_values():
    c, seen = client((200, {"updatedCells": 2}))
    SheetsTools(c).update({"planilha_id": "s1", "intervalo": "A1:B1", "valores": [["x", 2]]})
    method, host, path, body = seen[1]
    assert method == "PUT" and "valueInputOption=RAW" in path
    assert json.loads(body) == {"range": "A1:B1", "majorDimension": "ROWS", "values": [["x", 2]]}


@pytest.mark.parametrize(
    "change",
    [
        {"intervalo": ""},
        {"intervalo": "A" * 101},
        {"intervalo": "A1?x=1"},
        {"valores": []},
        {"valores": "x"},
        {"valores": [["x"]] * 21},
        {"valores": [["x"] * 21]},
        {"valores": [[{"a": 1}]]},
        {"valores": [[True]]},
        {"valores": [["x" * 501]]},
        {"planilha_id": "../x"},
    ],
)
def test_sheets_update_validates(change):
    c, seen = client()
    args = {"planilha_id": "s1", "intervalo": "A1:B1", "valores": [["x", 2]], **change}
    with pytest.raises(ValueError):
        SheetsTools(c).update(args)
    assert seen == []


def test_tasks_names_and_flags():
    found = TasksTools(client()[0]).tools()
    assert set(found) == {"tarefas_listar", "tarefas_criar", "tarefas_concluir"}
    assert {n for n in found if is_write_tool(n)} == {"tarefas_criar", "tarefas_concluir"}


def test_tasks_list_open_only_default_list():
    c, seen = client(
        (
            200,
            {
                "items": [
                    {
                        "id": "t1",
                        "title": "A",
                        "due": "2026-11-12T00:00:00.000Z",
                        "notes": "n",
                        "x": 1,
                    }
                ]
            },
        )
    )
    out = json.loads(TasksTools(c).list({}))
    assert out == [{"id": "t1", "titulo": "A", "vencimento": "2026-11-12", "notas": "n"}]
    assert seen[1][1:3] == (
        "www.googleapis.com",
        "/tasks/v1/lists/@default/tasks?showCompleted=false&maxResults=50",
    )


def test_tasks_create_with_due_date():
    c, seen = client((200, {"id": "t9"}))
    out = TasksTools(c).create({"titulo": "Pagar", "notas": "n", "vencimento": "2026-11-12"})
    assert json.loads(seen[1][3]) == {
        "title": "Pagar",
        "notes": "n",
        "due": "2026-11-12T00:00:00.000Z",
    }
    assert seen[1][0:3] == ("POST", "www.googleapis.com", "/tasks/v1/lists/@default/tasks")
    assert "t9" in out


@pytest.mark.parametrize(
    "args",
    [
        {},
        {"titulo": ""},
        {"titulo": "a" * 201},
        {"titulo": "a", "vencimento": "12/11/2026"},
        {"titulo": "a", "vencimento": "2026-13-40"},
        {"titulo": "a", "lista": "x"},
    ],
)
def test_tasks_create_validates(args):
    c, seen = client()
    with pytest.raises(ValueError):
        TasksTools(c).create(args)
    assert seen == []


def test_tasks_complete_patches_status():
    c, seen = client((200, {"id": "t1"}))
    TasksTools(c).complete({"tarefa_id": "t1"})
    assert seen[1][0:3] == ("PATCH", "www.googleapis.com", "/tasks/v1/lists/@default/tasks/t1")
    assert json.loads(seen[1][3]) == {"status": "completed"}


def test_loaders(tmp_path):
    path = tmp_path / "t.json"
    path.write_text(json.dumps({**CREDS, "scope": " ".join(ALL_SCOPES)}), encoding="utf-8")
    assert len(load_sheets_tools(str(path))) == 2 and len(load_tasks_tools(str(path))) == 3
    path.write_text(json.dumps({**CREDS, "scope": ALL_SCOPES[0]}), encoding="utf-8")
    assert load_sheets_tools(str(path)) == {} and load_tasks_tools(str(path)) == {}
