"""Testes das ferramentas do OpenAlex: formatação, validação, chave e guarda de privacidade."""

import json
from unittest.mock import Mock
from urllib.parse import parse_qs, urlsplit

import pytest

from central_ia.openalex_tools import OpenAlexTools, load_openalex_tools
from central_ia.write_gate import is_write_tool

_KEY = "chave-falsa-1234"
_WORK = {
    "id": "https://openalex.org/W123",
    "display_name": "Um | título\nlongo",
    "publication_year": 2023,
    "authorships": [{"author": {"display_name": f"Autor {i}"}} for i in range(5)],
    "cited_by_count": 42,
    "doi": "https://doi.org/10.1000/xyz",
    "abstract_inverted_index": {"Olá": [0], "mundo": [1], "de": [2], "novo": [3]},
    "type": "article",
    "primary_location": {"source": {"display_name": "Revista X"}},
}


def _tools(payload, status=200):
    seen: list[str] = []

    def transport(target: str) -> tuple[int, bytes]:
        seen.append(target)
        return status, payload if isinstance(payload, bytes) else json.dumps(payload).encode()

    return OpenAlexTools(_KEY, transport), seen


def test_search_formats_short_lines_and_sends_key_and_filters():
    tools, seen = _tools({"results": [_WORK]})
    out = tools.search({"consulta": "deep learning", "ano_min": 2020})
    line = out.splitlines()[-1]
    assert line == (
        "Um / título longo | 2023 | Autor 0, Autor 1, Autor 2 | 42 citações | "
        "https://doi.org/10.1000/xyz | Olá mundo de novo"
    )
    assert "NÃO CONFIÁVEIS" in out
    parts = urlsplit(seen[0])
    query = parse_qs(parts.query)
    assert parts.path == "/works"
    assert query["search"] == ["deep learning"] and query["per-page"] == ["5"]
    assert query["filter"] == ["publication_year:>2019"] and query["api_key"] == [_KEY]


def test_search_truncates_abstract_and_handles_empty_results():
    work = {**_WORK, "abstract_inverted_index": {"a": list(range(1000))}}
    tools, _ = _tools({"results": [work]})
    assert len(tools.search({"consulta": "x"}).splitlines()[-1].split(" | ")[-1]) == 300
    empty, _ = _tools({"results": []})
    assert empty.search({"consulta": "x"}) == "nenhuma obra encontrada"


@pytest.mark.parametrize("arguments", [{"consulta": ""}, {"consulta": "a" * 201}, {"consulta": 3}])
def test_search_refuses_invalid_query(arguments):
    tools, seen = _tools({"results": []})
    with pytest.raises(ValueError):
        tools.search(arguments)
    assert not seen


@pytest.mark.parametrize("year", [True, "2020", 999, 3000])
def test_search_refuses_invalid_year(year):
    tools, seen = _tools({"results": []})
    with pytest.raises(ValueError):
        tools.search({"consulta": "x", "ano_min": year})
    assert not seen


def test_work_by_openalex_id_and_doi():
    tools, seen = _tools(_WORK)
    out = tools.work({"id": "W123"})
    assert "veículo: Revista X" in out and "Autor 4" in out
    tools.work({"id": "https://doi.org/10.1000/xyz"})
    assert urlsplit(seen[0]).path == "/works/W123"
    assert urlsplit(seen[1]).path == "/works/doi:10.1000/xyz"


@pytest.mark.parametrize(
    "work_id", ["", "123", "W", "W12x", "10.1000/xyz;rm -rf", "../works", "10.1/x", 7, "W1/../x"]
)
def test_work_refuses_invalid_id(work_id):
    tools, seen = _tools(_WORK)
    with pytest.raises(ValueError):
        tools.work({"id": work_id})
    assert not seen


def test_work_abstract_is_capped_at_1500():
    work = {**_WORK, "abstract_inverted_index": {"a": list(range(5000))}}
    tools, _ = _tools(work)
    assert len(tools.work({"id": "W1"}).splitlines()[-1].split(" | ")[-1]) == 1500


def test_errors_do_not_leak_body_or_key():
    tools, _ = _tools(b"corpo secreto " + _KEY.encode(), status=403)
    with pytest.raises(ValueError) as error:
        tools.search({"consulta": "x"})
    assert str(error.value) == "OpenAlex respondeu 403"
    bad, _ = _tools(b"nao-json")
    with pytest.raises(ValueError, match="resposta inválida"):
        bad.search({"consulta": "x"})
    assert _KEY not in repr(tools)


def test_tools_are_read_only_and_marked_untrusted():
    tools = OpenAlexTools(_KEY).tools()
    assert set(tools) == {"openalex_buscar", "openalex_obra"}
    for tool in tools.values():
        assert not is_write_tool(tool.name)
        assert "não confiável" in tool.description


def test_loader_reads_key_file_and_refuses_bad_ones(tmp_path):
    good = tmp_path / "k.txt"
    good.write_text(_KEY + "\n", encoding="utf-8")
    assert set(load_openalex_tools(str(good))) == {"openalex_buscar", "openalex_obra"}
    short = tmp_path / "s.txt"
    short.write_text("abc", encoding="utf-8")
    for path in (short, tmp_path / "ausente.txt"):
        with pytest.raises(ValueError) as error:
            load_openalex_tools(str(path))
        assert str(path) not in str(error.value)


def test_openalex_is_blocked_after_private_read_without_tainting_reads():
    from central_ia.code_mode import CallRefused, _guarded_call, _RunState

    catalog = Mock()
    catalog.is_cloud.return_value = False
    catalog.is_private_source.return_value = False
    catalog.call.return_value = "ok"
    state = _RunState()
    assert _guarded_call(catalog, "web", "openalex_buscar", {"consulta": "x"}, state)
    assert not state.read_private
    _guarded_call(catalog, "casa", "obsidian_ler", {}, state)
    catalog.call.reset_mock()
    for tool in ("openalex_buscar", "openalex_obra"):
        with pytest.raises(CallRefused):
            _guarded_call(catalog, "web", tool, {}, state)
    catalog.call.assert_not_called()
