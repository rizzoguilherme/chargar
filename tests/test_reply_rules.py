"""Regras de formato do Telegram entregues ao agente da consulta."""

from central_ia.reply_rules import telegram_rules


def test_regras_pedem_texto_simples_em_portugues_e_nao_usam_markdown():
    rules = telegram_rules()
    assert "Telegram" in rules and "português" in rules
    assert "tabela" in rules and "asterisco" in rules
    assert "**" not in rules and "#" not in rules.replace("# de título", "")


def test_regras_sao_estaveis_entre_chamadas():
    assert telegram_rules() == telegram_rules()
