"""Formatação restrita e divisão sem perda de texto para o Telegram."""

import html
from html.parser import HTMLParser

import pytest

from central_ia.telegram_format import render_html, split_message


class _VisibleText(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack = []
        self.text = ""

    def handle_starttag(self, tag, attrs):
        assert tag in {"b", "i", "code", "pre"}
        assert not attrs
        self.stack.append(tag)

    def handle_endtag(self, tag):
        assert self.stack.pop() == tag

    def handle_data(self, data):
        self.text += data


def _visible(block):
    parser = _VisibleText()
    parser.feed(block)
    parser.close()
    assert not parser.stack
    return parser.text


def test_escapa_html():
    assert render_html('a < b & <script> "x"') == "a &lt; b &amp; &lt;script&gt; &quot;x&quot;"


def test_converte_negrito_italico_codigo():
    assert render_html("**oi** _x_ `c` *y*") == "<b>oi</b> <i>x</i> <code>c</code> <i>y</i>"


def test_bloco_de_codigo_vira_pre():
    assert render_html("```a < b\n**literal**``` a") == "<pre>a &lt; b\n**literal**</pre> a"
    assert render_html("`**literal** &`") == "<code>**literal** &amp;</code>"


@pytest.mark.parametrize("text", ["**aberto", "*aberto", "_aberto", "`aberto", "```a\n`b`"])
def test_marcacao_sem_fechar_fica_literal(text):
    assert render_html(text) == html.escape(text)


def test_marcacoes_nao_permitidas_ficam_literais():
    text = "# título\n~~risco~~ __texto__ ***texto*** [link](https://example.com)"
    assert render_html(text) == html.escape(text)


def test_identificadores_com_underscore_ficam_literais():
    assert (
        render_html("notion_criar_pagina CONFIRMO ESCRITA")
        == "notion_criar_pagina CONFIRMO ESCRITA"
    )


def test_split_exato_4096_e_4097():
    assert split_message("a" * 4096) == ["a" * 4096]
    assert split_message("a" * 4097) == ["a" * 4096, "a"]


@pytest.mark.parametrize("text", ["a" * 9000, "<>&\"'😀" * 1800])
def test_split_sem_espacos_nao_perde_caracter(text):
    blocks = split_message(text)
    assert all(0 < len(block) <= 4096 for block in blocks)
    assert "".join(blocks) == html.escape(text)
    assert "".join(_visible(block) for block in blocks).replace(" ", "").replace(
        "\n", ""
    ) == text.replace(" ", "").replace("\n", "")


@pytest.mark.parametrize("marker", ["**", "*", "_", "`", "```"])
def test_split_nao_atravessa_tag(marker):
    text = "ab & < cd\n" * 1000 + "fim"
    blocks = split_message("antes " + marker + text + marker + " depois")
    assert all(len(block) <= 4096 for block in blocks)
    assert "".join(_visible(block) for block in blocks) == "antes " + text + " depois"


@pytest.mark.parametrize(
    ("text", "first"),
    [
        ("a\n\nb c\nd efghijk", "a\n\nb c\nd "),
        ("ab\ncd efghijk", "ab\ncd "),
        ("ab cd efghijk", "ab cd "),
    ],
)
def test_split_prefere_paragrafo_linha_espaco(text, first):
    blocks = split_message(text, limit=10)
    assert blocks[0] == first
    assert "".join(blocks) == text


def test_split_prefere_limite_mais_distante():
    text = "a\n\n" + "b " * 3000
    blocks = split_message(text, limit=4096)
    assert len(blocks[0]) > 3
    assert "".join(blocks) == text


def test_split_nao_produz_bloco_so_de_espacos():
    text = "a" * 4095 + " \n" * 4096 + "b"
    blocks = split_message(text, limit=4096)
    assert all(block.strip() for block in blocks)
    assert all(len(block) <= 4096 for block in blocks)
    visible = "".join(_visible(block) for block in blocks)
    assert visible.replace(" ", "").replace("\n", "") == text.replace(" ", "").replace("\n", "")


def test_split_preserva_conferencia_e_confirmacao():
    text = "Confira antes de aprovar:\nvalor: R$ 20,00\nCONFIRMO ESCRITA\nCONFIRMO ou REPROVAR"
    assert "".join(_visible(block) for block in split_message(text, limit=40)) == text


@pytest.mark.parametrize("limit", [0, -1])
def test_split_recusa_limite_invalido(limit):
    with pytest.raises(ValueError):
        split_message("abc", limit=limit)


@pytest.mark.parametrize("text", ["* primeiro\n* segundo", "Calcule 2 * 3 * 4", "** **"])
def test_asteriscos_de_lista_operacao_e_espacos_ficam_literais(text):
    assert render_html(text) == text


@pytest.mark.parametrize("marker, tag", [("`", "code"), ("```", "pre")])
def test_enfase_aberta_nao_consumo_codigo(marker, tag):
    text = f"texto *sem fim\n\n{marker}x * y{marker}"
    assert render_html(text) == f"texto *sem fim\n\n<{tag}>x * y</{tag}>"
