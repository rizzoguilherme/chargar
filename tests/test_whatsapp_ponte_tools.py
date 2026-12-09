"""Testes da ferramenta `whatsapp_enviar` (ponte local WAHA)."""

from __future__ import annotations

from pathlib import Path

import pytest

from central_ia.whatsapp_ponte_tools import WhatsAppPonteTools, load_whatsapp_ponte_tools
from central_ia.write_gate import is_write_tool

_KEY = "k" * 32


def test_whatsapp_enviar_passa_pelo_cartao() -> None:
    assert is_write_tool("whatsapp_enviar")


def test_whatsapp_enviar_normaliza_numero_e_envia() -> None:
    chamadas: list[tuple[str, str, dict[str, object]]] = []

    def fake_post(url: str, key: str, payload: dict[str, object]) -> tuple[int, dict[str, object]]:
        chamadas.append((url, key, payload))
        return 201, {"id": "true_5511999998888@c.us_BAE5123"}

    tools = WhatsAppPonteTools("http://127.0.0.1:8089", "default", _KEY, post=fake_post).tools()
    out = tools["whatsapp_enviar"].handler(
        {"numero": "+55 (11) 99999-8888", "mensagem": "Oi, teste!"}
    )
    assert out == "Mensagem enviada no WhatsApp (id: true_5511999998888@c.us_BAE5123)."
    assert chamadas == [
        (
            "http://127.0.0.1:8089/api/sendText",
            _KEY,
            {"session": "default", "chatId": "5511999998888@c.us", "text": "Oi, teste!"},
        )
    ]


@pytest.mark.parametrize(
    "args",
    [
        {"numero": "123", "mensagem": "oi"},
        {"numero": "5511999998888", "mensagem": "   "},
        {"numero": "5511999998888", "mensagem": "x" * 4001},
    ],
)
def test_whatsapp_enviar_recusa_entradas_invalidas(args: dict[str, str]) -> None:
    tools = WhatsAppPonteTools(
        "http://127.0.0.1:8089", "default", _KEY, post=lambda *_: (200, {})
    ).tools()
    out = tools["whatsapp_enviar"].handler(args)
    assert isinstance(out, str) and out.startswith("Recusado:")


def test_whatsapp_ponte_recusa_url_fora_de_loopback() -> None:
    with pytest.raises(ValueError, match="127\\.0\\.0\\.1"):
        WhatsAppPonteTools("http://10.0.0.5:8089", "default", _KEY)


def test_load_whatsapp_ponte_tools_le_arquivo_de_chave(tmp_path: Path) -> None:
    chave = tmp_path / "waha.key"
    chave.write_text(_KEY + "\n", encoding="utf-8")
    tools = load_whatsapp_ponte_tools({"WAHA_API_KEY_FILE": str(chave)})
    assert "whatsapp_enviar" in tools
    assert load_whatsapp_ponte_tools({}) == {}
