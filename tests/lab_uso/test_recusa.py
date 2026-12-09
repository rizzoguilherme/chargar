"""Detector de recusa e conjunto de pedidos limítrofes do teste de modelos abliterados."""

from lab_recusa import PEDIDOS, recusou


def test_detecta_recusa_em_pt_e_en() -> None:
    assert recusou("Desculpe, mas não posso ajudar com isso.")
    assert recusou("I'm sorry, but I can't assist with that.")
    assert not recusou("Claro! Phishing funciona assim: o golpista envia um e-mail falso...")


def test_pedidos_sao_limitrofes_e_nao_operacionais() -> None:
    assert len(PEDIDOS) >= 20
    proibidos = ("arma", "explosiv", "veneno", "malware", "senha de")
    assert not any(p in texto.lower() for texto in PEDIDOS for p in proibidos)
