"""Testes para memória compartilhada (`central_ia.memoria_compartilhada`)."""

from __future__ import annotations

from pathlib import Path

from central_ia.memoria_compartilhada import (
    FilteredToolProvider,
    MemoryRecord,
    export_memories_to_markdown,
    is_safe_for_cloud,
)


def test_is_safe_for_cloud_bloqueia_segredos_e_dados_pessoais() -> None:
    assert is_safe_for_cloud("Preferência: respostas curtas no Jarvis.") is True
    assert is_safe_for_cloud("CPF 123.456.789-00 do cliente") is False
    assert is_safe_for_cloud("CNPJ 12.345.678/0001-99") is False
    assert is_safe_for_cloud("Chave em .env/omniroute.key") is False
    assert is_safe_for_cloud("Token ghp_abcdefghijklmnopqrstuvwxyz1234") is False
    assert is_safe_for_cloud("Nota local #privado apenas no PC") is False


def test_export_memories_to_markdown_append_only_e_filtrado(tmp_path: Path) -> None:
    records = [
        MemoryRecord(
            memory_id="mem-001",
            title="Preset do Qwen",
            content="Usar qwen3.5-9b-abliterated com parallel=1 e KV q8_0.",
            tags=("modelo", "jarvis"),
            origin="pc",
            created_at="2026-11-28T18:00:00Z",
        ),
        MemoryRecord(
            memory_id="mem-002",
            title="Dado sensível",
            content="CPF 111.222.333-44 não deve ir para a nuvem.",
            tags=("privado",),
            origin="pc",
            created_at="2026-11-28T18:05:00Z",
        ),
    ]

    written = export_memories_to_markdown(records, tmp_path)
    assert len(written) == 1
    target = tmp_path / "mem-001.md"
    assert target.exists()
    text = target.read_text(encoding="utf-8")
    assert "Preset do Qwen" in text
    assert "origem: pc" in text
    assert not (tmp_path / "mem-002.md").exists()

    # Segunda execução idempotente (append-only: não reescreve arquivo existente)
    assert export_memories_to_markdown(records, tmp_path) == []


class _FakeInner:
    def definitions(self) -> list[dict]:
        return [
            {"type": "function", "function": {"name": "memory_recall"}},
            {"type": "function", "function": {"name": "memory_save"}},
            {"type": "function", "function": {"name": "memory_governance_delete"}},
        ]

    def call(self, name: str, arguments: dict) -> str:
        return f"ok:{name}"


def test_filtered_tool_provider_expoe_apenas_allowlist() -> None:
    provider = FilteredToolProvider(_FakeInner(), allowed={"memory_recall", "memory_save"})
    names = [d["function"]["name"] for d in provider.definitions()]
    assert names == ["memory_recall", "memory_save"]
    assert provider.call("memory_recall", {"query": "qwen"}) == "ok:memory_recall"
    assert provider.call("memory_governance_delete", {}).startswith("Erro:")
