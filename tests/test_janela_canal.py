"""Testes da lista do que a janela do Chargar pode pedir (o resto vai só pelo Telegram)."""

import pytest

from central_ia.janela_canal import window_refusal
from central_ia.telegram_runtime import looks_like_gru

_REFUSED = "Este comando só funciona pelo Telegram."
_GRU_REFUSED = "GRU só pelo Telegram."


@pytest.mark.parametrize("text", ["oi", "/contexto", "/zerar", "/ZERAR", "procure final v5"])
def test_janela_aceita_texto_livre_e_dois_comandos(text):
    assert window_refusal(text, is_gru=looks_like_gru) is None


@pytest.mark.parametrize(
    "text",
    [
        "/sessoes",
        "/sessao x",
        "/enviar a b",
        "/aprovar a",
        "/recusar a",
        "/encerrar a",
        "/claude oi",
        "/codex oi",
        "/agy oi",
        "/salvar",
        "/video u",
        "/desligar",
        "/maestri",
        "/start",
        "ligar o pc",
        "reiniciar a e2",
    ],
)
def test_janela_recusa_comandos_e_frases_do_wire_e_da_e2(text):
    assert window_refusal(text, is_gru=looks_like_gru) == _REFUSED


def test_janela_recusa_gru_com_texto_proprio():
    assert window_refusal("cnpj 00.000.000/0001-00", is_gru=looks_like_gru) == _GRU_REFUSED
