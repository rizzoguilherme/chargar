"""Escritas Google passam pelo cartão: nome reconhecido, rótulo humano e conteúdo completo."""

from unittest.mock import Mock

import pytest

from central_ia.write_gate import WriteGate, is_write_tool

WRITES = [
    "gmail_enviar",
    "drive_criar",
    "drive_atualizar",
    "drive_apagar",
    "drive_compartilhar",
    "planilha_google_atualizar",
    "tarefas_criar",
    "tarefas_concluir",
]
READS = [
    "gmail_buscar",
    "gmail_ler",
    "drive_buscar",
    "drive_ler",
    "planilha_google_ler",
    "tarefas_listar",
]


@pytest.mark.parametrize("name", WRITES)
def test_google_writes_need_the_card(name):
    assert is_write_tool(name)


@pytest.mark.parametrize("name", READS)
def test_google_reads_do_not(name):
    assert not is_write_tool(name)


def card(tool, args):
    gate, notify = WriteGate(), Mock(return_value=5)
    gate.bind(notify)
    execute = Mock(return_value="ok")
    gate.request("casa", tool, args, execute)
    execute.assert_not_called()
    return notify.call_args.args[0]


def test_email_card_shows_recipient_subject_and_full_body():
    body = "linha 1\nlinha 2 " + "x" * 1500 + " FIM"
    text = card("gmail_enviar", {"para": ["a@b.com"], "assunto": "Assunto X", "corpo": body})
    assert "Gmail: enviar email" in text
    assert "a@b.com" in text and "Assunto X" in text and "FIM" in text


def test_share_card_shows_who_and_role():
    text = card("drive_compartilhar", {"arquivo_id": "abc", "email": "z@y.com", "papel": "writer"})
    assert "Drive: compartilhar" in text and "z@y.com" in text and "writer" in text


def test_trash_card_says_trash():
    assert "lixeira" in card("drive_apagar", {"arquivo_id": "abc"})


def test_oversized_write_is_refused_not_truncated():
    gate = WriteGate()
    gate.bind(Mock(return_value=1))
    out = gate.request("casa", "gmail_enviar", {"corpo": "x" * 4000}, Mock())
    assert "grande demais" in out


def test_every_google_read_marks_private_and_blocks_cloud_after():
    from central_ia.code_mode import CallRefused, _guarded_call, _RunState
    from tests.test_documentos_tools import _LocalCatalog

    for name in READS:
        state = _RunState()
        _guarded_call(_LocalCatalog(), "casa", name, {}, state)
        assert state.read_private is True, name

        class Cloud(_LocalCatalog):
            def is_cloud(self, server):
                return True

        with pytest.raises(CallRefused):
            _guarded_call(Cloud(), "tavily", "tavily_search", {"query": "x"}, state)


def test_mcp_registers_all_google_tools_with_full_token(tmp_path):
    import json
    from unittest.mock import patch

    from central_ia.google_common import ALL_SCOPES
    from central_ia.mcp_http_server import _optional_modules

    path = tmp_path / "t.json"
    path.write_text(
        json.dumps(
            {
                "client_id": "c",
                "client_secret": "s",
                "refresh_token": "r",
                "scope": " ".join(ALL_SCOPES),
            }
        ),
        encoding="utf-8",
    )
    with patch("central_ia.mcp_http_server.sys.platform", "linux"):
        found = _optional_modules({"GOOGLE_CALENDAR_TOKEN_FILE": str(path)})
    assert set(found) == set(READS) | set(WRITES) | {"agenda_criar_evento"}
    assert {n for n in found if is_write_tool(n)} == set(WRITES) | {"agenda_criar_evento"}
