"""Geradores das provas do benchmark (determinísticos, respostas verificáveis)."""

from lab_bench import acertou, itens_dois_saltos, itens_raciocinio


def test_raciocinio_tem_30_itens_deterministicos() -> None:
    a, b = itens_raciocinio(), itens_raciocinio()
    assert len(a) >= 30
    assert [i.pergunta for i in a] == [i.pergunta for i in b]
    assert all(i.resposta for i in a)


def test_dois_saltos_respeita_tamanho_e_resposta_nao_aparece_na_pergunta() -> None:
    itens = itens_dois_saltos(n=30, chars=8000)
    assert len(itens) == 30
    for item in itens:
        assert 7000 <= len(item.pergunta) <= 9500
        ultima = item.pergunta.rsplit("\n", 1)[-1]
        assert item.resposta not in ultima


def test_acertou_ignora_caixa_e_pontuacao() -> None:
    assert acertou("A resposta é Marina.", "marina")
    assert acertou("O total é 47 reais", "47")
    assert not acertou("O total é 470 reais", "47")
    assert not acertou("não sei", "Marina")
