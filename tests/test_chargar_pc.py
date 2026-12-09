"""Testes da entrada `chargar_pc`: pipeline do Chargar no PC, sem polling, só em loopback."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from central_ia import chargar_pc


@pytest.fixture
def values(tmp_path: Path) -> dict[str, str]:
    """Ambiente válido: `casa` com token_file existente e token da janela."""
    token = tmp_path / "casa.key"
    token.write_text("x" * 40, encoding="utf-8")
    janela = tmp_path / "janela.key"
    janela.write_text("y" * 40, encoding="utf-8")
    servidores = tmp_path / "mcp-servers.json"
    servidores.write_text(
        json.dumps(
            [{"name": "casa", "url": "http://100.0.0.1:8700/mcp", "token_file": str(token)}]
        ),
        encoding="utf-8",
    )
    return {"MCP_SERVERS_FILE": str(servidores), "AVATAR_TOKEN_FILE": str(janela)}


def test_config_valida_usa_loopback_por_padrao(values: dict[str, str]) -> None:
    config = chargar_pc.config_chargar_pc(values)
    assert config.values["AVATAR_DECISION_PEER"] == "127.0.0.1"
    assert config.values["CHARGAR_VOICE_HOST"] == "127.0.0.1"
    assert config.values["CHARGAR_VOICE_PORT"] == "8086"
    assert config.window[0] == "127.0.0.1"


def test_recusa_sem_token_do_casa(values: dict[str, str], tmp_path: Path) -> None:
    servidores = Path(values["MCP_SERVERS_FILE"])
    dados = json.loads(servidores.read_text(encoding="utf-8"))
    dados[0]["token_file"] = str(tmp_path / "nao-existe.key")
    servidores.write_text(json.dumps(dados), encoding="utf-8")
    with pytest.raises(ValueError, match="casa"):
        chargar_pc.config_chargar_pc(values)


def test_recusa_sem_servidor_casa(values: dict[str, str]) -> None:
    Path(values["MCP_SERVERS_FILE"]).write_text("[]", encoding="utf-8")
    with pytest.raises(ValueError, match="casa"):
        chargar_pc.config_chargar_pc(values)


def test_recusa_decision_peer_fora_do_loopback(values: dict[str, str]) -> None:
    with pytest.raises(ValueError, match="AVATAR_DECISION_PEER"):
        chargar_pc.config_chargar_pc({**values, "AVATAR_DECISION_PEER": "100.1.2.3"})


def test_voz_so_em_127_0_0_1(values: dict[str, str]) -> None:
    with pytest.raises(ValueError, match="CHARGAR_VOICE_HOST"):
        chargar_pc.config_chargar_pc({**values, "CHARGAR_VOICE_HOST": "0.0.0.0"})  # noqa: S104


def test_janela_so_em_loopback(values: dict[str, str]) -> None:
    with pytest.raises(ValueError, match="AVATAR_HOST"):
        chargar_pc.config_chargar_pc({**values, "AVATAR_HOST": "100.1.2.3"})


def test_nao_faz_polling_do_telegram(
    values: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    chamadas: list[str] = []

    class FakePoller:
        def run_forever(self, *_: object) -> None:
            chamadas.append("run_forever")

        window_say = window_decision = window_cancel = None

    monkeypatch.setattr(chargar_pc, "_carregar_ambiente", lambda: values)
    monkeypatch.setattr(chargar_pc, "build_poller", lambda *_a, **_k: FakePoller())
    monkeypatch.setattr(chargar_pc, "_serve_window", lambda *_a: chamadas.append("janela"))
    assert chargar_pc.main([], wait=lambda: None) == 0
    assert chamadas == ["janela"]
