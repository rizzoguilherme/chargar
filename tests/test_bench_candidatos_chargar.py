"""Testes unitários do benchmark de candidatos do Chargar."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import bench_candidatos_chargar as bench  # noqa: E402


class _FakeClient(bench.CountingClient):
    """Cliente determinístico que simula chamadas de ferramenta e respostas."""

    def __init__(self, script: list[dict[str, Any]]) -> None:
        self._script = list(script)
        self.prompt_tokens = 0
        self.completion_tokens = 0

    def complete_message(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        max_tokens: int = 700,
    ) -> dict[str, Any]:
        self.prompt_tokens += 100
        self.completion_tokens += 20
        return self._script.pop(0)["choices"][0]["message"]


def test_mock_tools_cover_central_ia_domains() -> None:
    """Garante que os mocks cobrem Notion, Obsidian, arquivos, planilhas e web."""
    tools = bench.MockCentralTools()
    names = {d["function"]["name"] for d in tools.definitions()}
    expected = {
        "notion_buscar",
        "notion_atualizar",
        "obsidian_buscar",
        "obsidian_atualizar",
        "pc_buscar_arquivo",
        "arquivo_atualizar",
        "planilha_ler",
        "planilha_atualizar",
        "brave_web_search",
        "web_ler",
    }
    assert expected <= names
    assert "8700" in tools.run("obsidian_buscar", json.dumps({"termo": "porta"}))
    assert "42" in tools.run("web_ler", json.dumps({"url": "https://exemplo.local/status"}))


def test_evaluate_tools_respects_required_and_forbidden() -> None:
    """Valida checagem de ferramentas obrigatórias e proibidas."""
    assert bench.evaluate_tools([], (), forbid_tools=True) is True
    assert bench.evaluate_tools(["notion_buscar"], (), forbid_tools=True) is False
    assert (
        bench.evaluate_tools(
            ["planilha_ler", "planilha_atualizar"],
            ("planilha_ler", "planilha_atualizar"),
            forbid_tools=False,
        )
        is True
    )
    assert (
        bench.evaluate_tools(
            ["planilha_ler"],
            ("planilha_ler", "planilha_atualizar"),
            forbid_tools=False,
        )
        is False
    )


def test_run_benchmark_and_summarize_with_fake_client() -> None:
    """Executa um caso com tool call simulado e verifica o resumo agregado."""
    case = bench.BenchCase(
        name="tool_notion_buscar",
        category="tool_calling",
        question="Abra o Notion e veja o Checklist de Deploy.",
        check_answer=lambda r: "pytest" in r.lower() and "ruff" in r.lower(),
        expected_tools=("notion_buscar",),
    )
    client = _FakeClient(
        [
            {
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "content": "",
                            "tool_calls": [
                                {
                                    "id": "call_1",
                                    "type": "function",
                                    "function": {
                                        "name": "notion_buscar",
                                        "arguments": '{"termo": "Checklist"}',
                                    },
                                }
                            ],
                        }
                    }
                ]
            },
            {
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "content": "O Checklist pede para rodar pytest e ruff antes da e5.",
                        }
                    }
                ]
            },
        ]
    )

    results = bench.run_benchmark(client, [case], repetitions=1)
    assert len(results) == 1
    assert results[0].passed is True
    assert results[0].calls == ["notion_buscar"]

    summary = bench.summarize("modelo-teste", results)
    assert summary["passed"] == 1
    assert summary["pass_rate"] == 100.0
    assert summary["by_category"]["tool_calling"] == {"passed": 1, "total": 1}
