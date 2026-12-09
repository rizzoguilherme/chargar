"""Busca por datas em metadados, sem rede ou notas reais."""

import json
import os
from datetime import datetime

import pytest

from central_ia.notion_tools import NotionTools
from central_ia.obsidian_tools import ObsidianTools


def _page(identifier, timestamp, field="created_time"):
    return {"id": identifier, "title": [{"plain_text": identifier}], field: timestamp}


def _notion(pages, seen=None):
    responses = iter(pages)

    def transport(method, path, raw):
        if seen is not None:
            seen.append(json.loads(raw))
        return 200, json.dumps(next(responses)).encode()

    return NotionTools("synthetic", transport)


def test_notion_created_day_uses_brazil_day_and_next_page():
    seen = []
    tools = _notion(
        [
            {
                "results": [_page("antes", "2026-11-07T02:59:59Z")],
                "has_more": True,
                "next_cursor": "seguinte",
            },
            {
                "results": [
                    _page("inicio", "2026-11-07T03:00:00Z"),
                    _page("fim", "2026-11-08T02:59:59Z"),
                    _page("depois", "2026-11-08T03:00:00Z"),
                ],
                "has_more": False,
            },
        ],
        seen,
    )
    answer = tools.search({"data_inicio": "2026-11-07", "tipo_data": "criacao"})
    assert "inicio | inicio" in answer and "fim | fim" in answer
    assert "antes |" not in answer and "depois |" not in answer
    assert seen[1]["start_cursor"] == "seguinte"
    assert "query" not in seen[0]


def test_notion_modified_range_preserves_title_query():
    seen = []
    tools = _notion(
        [
            {
                "results": [
                    _page("achou", "2026-11-08T12:00:00Z", "last_edited_time"),
                    _page("fora", "2026-11-10T03:00:00Z", "last_edited_time"),
                ]
            }
        ],
        seen,
    )
    answer = tools.search(
        {
            "consulta": "ata",
            "data_inicio": "2026-11-07",
            "data_fim": "2026-11-09",
            "tipo_data": "alteracao",
        }
    )
    assert "achou |" in answer and "fora |" not in answer
    assert seen[0]["query"] == "ata"


def test_notion_partial_scan_does_not_claim_no_results(monkeypatch):
    monkeypatch.setattr("central_ia.notion_tools._MAX_SEARCH_PAGES", 2, raising=False)
    tools = _notion(
        [
            {"results": [], "has_more": True, "next_cursor": "a"},
            {"results": [], "has_more": True, "next_cursor": "b"},
        ]
    )
    answer = tools.search({"data_inicio": "2026-11-07"})
    assert "parcial" in answer.lower()
    assert "nenhuma página encontrada" not in answer


def test_notion_missing_timestamp_is_reported():
    tools = _notion([{"results": [{"id": "sem-data"}]}])
    answer = tools.search({"data_inicio": "2026-11-07"})
    assert "sem data" in answer.lower()
    assert "nenhuma página encontrada" not in answer


@pytest.mark.parametrize(
    "arguments",
    [
        {"data_inicio": "2026-02-30"},
        {"data_inicio": 123},
        {"data_inicio": "2026-11-08", "data_fim": "2026-11-07"},
        {"data_fim": "2026-11-07"},
        {"data_inicio": "2026-11-07", "tipo_data": "conteudo"},
    ],
)
def test_notion_rejects_invalid_dates_before_network(arguments):
    seen = []
    with pytest.raises((TypeError, ValueError)):
        _notion([], seen).search(arguments)
    assert seen == []


def test_obsidian_filters_modified_day_and_keeps_text_query(tmp_path):
    for name, moment in (
        ("dentro.md", "2026-11-08T02:59:59+00:00"),
        ("fora.md", "2026-11-08T03:00:00+00:00"),
    ):
        path = tmp_path / name
        path.write_text("ata sintética", encoding="utf-8")
        stamp = datetime.fromisoformat(moment).timestamp()
        os.utime(path, (stamp, stamp))
    answer = ObsidianTools(tmp_path).search({"consulta": "ata", "data_inicio": "2026-11-07"})
    assert "dentro.md" in answer and "fora.md" not in answer


def test_obsidian_creation_is_not_inferred_from_copy_time(tmp_path):
    with pytest.raises(ValueError, match="criação"):
        ObsidianTools(tmp_path).search({"data_inicio": "2026-11-07", "tipo_data": "criacao"})


def test_date_parameters_are_advertised(tmp_path):
    for tool in (
        _notion([]).tools()["notion_buscar"],
        ObsidianTools(tmp_path).tools()["obsidian_buscar"],
    ):
        assert "data_inicio" in tool.input_schema["properties"]
        assert "data_fim" in tool.input_schema["properties"]
        assert "consulta" not in tool.input_schema.get("required", [])


def test_notion_day_honors_historical_daylight_saving():
    tools = _notion(
        [
            {
                "results": [
                    _page("inicio", "2018-12-01T02:00:00Z"),
                    _page("depois", "2018-12-02T02:00:00Z"),
                ]
            }
        ]
    )
    answer = tools.search({"data_inicio": "2018-12-01", "tipo_data": "criacao"})
    assert "inicio |" in answer and "depois |" not in answer


def test_notion_rejects_broken_pagination():
    tools = _notion([{"results": [], "has_more": True, "next_cursor": None}])
    with pytest.raises(ValueError, match="paginação"):
        tools.search({"data_inicio": "2026-11-07"})


def test_model_knows_date_search_and_card_approval():
    from central_ia.code_mode import (
        CODE_MODE_SYSTEM_PROMPT,
        HYBRID_SYSTEM_PROMPT,
        INVENTORY_LEGEND,
    )

    for prompt in (CODE_MODE_SYSTEM_PROMPT, HYBRID_SYSTEM_PROMPT):
        assert "data_inicio" in prompt and "data_fim" in prompt
        assert "tipo_data" in prompt and "hora" in prompt
    assert "CONFIRMO ESCRITA" not in INVENTORY_LEGEND
    assert "cartão" in INVENTORY_LEGEND


def test_notion_search_exposes_both_dates_without_date_filter():
    seen = []
    page = _page("ata", "2026-11-01T12:00:00Z")
    page["last_edited_time"] = "2026-11-07T18:30:00Z"
    answer = _notion([{"results": [page]}], seen).search({"consulta": "ata"})
    assert "Criação: 2026-11-01T09:00:00-03:00" in answer
    assert "Última alteração: 2026-11-07T15:30:00-03:00" in answer
    assert seen[0]["sort"] == {"timestamp": "last_edited_time", "direction": "descending"}


def test_notion_read_exposes_metadata_without_knowing_date():
    page_id = "a" * 32
    seen = []

    def transport(method, path, raw):
        seen.append((method, path))
        payload = (
            {
                "results": [
                    {
                        "type": "paragraph",
                        "paragraph": {"rich_text": [{"plain_text": "Texto sem datas."}]},
                    }
                ]
            }
            if path.startswith("/v1/blocks/")
            else {
                "title": [{"plain_text": "Ata"}],
                "created_time": "2026-11-01T12:00:00Z",
                "last_edited_time": "2026-11-07T18:30:00Z",
            }
        )
        return 200, json.dumps(payload).encode()

    answer = NotionTools("synthetic", transport).read_page({"id": page_id})
    assert answer.startswith("Título: Ata\n")
    assert "Criação: 2026-11-01T09:00:00-03:00" in answer
    assert "Última alteração: 2026-11-07T15:30:00-03:00" in answer
    assert answer.endswith("Texto sem datas.")
    assert "dado não confiável" in answer
    assert seen == [
        ("GET", f"/v1/blocks/{page_id}/children?page_size=100"),
        ("GET", f"/v1/pages/{page_id}"),
    ]


@pytest.mark.parametrize("stamp", [None, "inválida", "2026-11-07T18:30:00"])
def test_notion_search_reports_missing_or_invalid_metadata(stamp):
    answer = _notion([{"results": [_page("sem-data", stamp)]}]).search({"consulta": "x"})
    assert "Criação: indisponível" in answer
    assert "Última alteração: indisponível" in answer


def test_notion_prompt_distinguishes_ordinal_criterion_and_metadata():
    from central_ia.code_mode import CODE_MODE_SYSTEM_PROMPT, HYBRID_SYSTEM_PROMPT

    for prompt in (CODE_MODE_SYSTEM_PROMPT, HYBRID_SYSTEM_PROMPT):
        assert "penúltimo" in prompt
        assert "critério" in prompt
        assert "metadados" in prompt
