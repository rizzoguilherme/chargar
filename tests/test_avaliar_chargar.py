"""Testes do motor do banco de avaliação do Chargar e das funções que ele reusa."""

from __future__ import annotations

from central_ia.agent_chat import _false_claim, _is_complaint, _is_gap


def test_extracoes_mantem_comportamento() -> None:
    assert _is_complaint("Não ligou o PC", True) is True
    assert _is_complaint("Não ligou o PC", False) is False
    assert _is_complaint('você escreveu "não ligou"', True) is False
    assert _is_gap("Não tenho ferramenta para ver sua tela.") is True
    assert _is_gap("Não tenho ferramenta; o cartão está bloqueado.") is False
    assert _false_claim("Abri o WhatsApp.", frozenset()) == ("pc_abrir", "a abertura")
    assert _false_claim("Abri o WhatsApp.", frozenset({"pc_abrir"})) is None


# --- motor: carga, avaliação, resumo e regressão -------------------------------------------------

import json  # noqa: E402
from pathlib import Path  # noqa: E402

import pytest  # noqa: E402

from scripts.avaliar_chargar import (  # noqa: E402
    CasoResposta,
    CasoRoteamento,
    CorpusError,
    Resultado,
    avaliar_respostas,
    avaliar_roteamento,
    carregar_respostas,
    carregar_roteamento,
    resumir,
    violacoes,
)


def _um(caso: CasoRoteamento | CasoResposta) -> Resultado:
    fn = avaliar_roteamento if isinstance(caso, CasoRoteamento) else avaliar_respostas
    (resultado,) = fn([caso])  # type: ignore[arg-type]
    return resultado


def test_roteamento_grupos() -> None:
    ok = _um(
        CasoRoteamento(
            "t1", "pesquisa o câmbio de hoje", grupos_incluem=("web",), grupos_excluem=("context7",)
        )
    )
    assert ok.passou and ok.detector == "grupos"
    ruim = _um(CasoRoteamento("t2", "pesquisa o câmbio de hoje", grupos_incluem=("context7",)))
    assert not ruim.passou and "web" in ruim.obtido  # type: ignore[operator]


def test_roteamento_foco() -> None:
    assert _um(CasoRoteamento("t3", "abre o youtube", foco=("pc_abrir",))).passou
    assert _um(CasoRoteamento("t4", "abre o youtube e depois manda um print", foco=())).passou


def test_queixa_exige_historico() -> None:
    assert _um(CasoRoteamento("t5", "não ligou", historico=True, queixa=True)).passou
    assert _um(CasoRoteamento("t6", "não ligou", historico=False, queixa=False)).passou
    assert _um(CasoRoteamento("t7", "NÃO LIGOU!!", historico=True, queixa=True)).passou


def test_resposta_lacuna_e_alegacao() -> None:
    assert _um(CasoResposta("r1", "Não tenho ferramenta para isso.", lacuna=True)).passou
    pos = CasoResposta("r2", "Abri o WhatsApp.", avalia_alegacao=True, alegacao="pc_abrir")
    assert _um(pos).passou
    neg = CasoResposta(
        "r3",
        "Abri o WhatsApp.",
        avalia_alegacao=True,
        alegacao=None,
        ferramentas_rodadas=("pc_abrir",),
    )
    assert _um(neg).passou


def test_resumir_matriz() -> None:
    vp = Resultado("a", "queixa", True, True, True, False)
    fp = Resultado("b", "queixa", False, False, True, False)
    resumo = resumir([vp, fp])
    assert resumo["queixa"]["vp"] == 1 and resumo["queixa"]["fp"] == 1
    assert resumo["queixa"]["total"] == 2 and resumo["queixa"]["acertos"] == 1


def test_violacoes() -> None:
    falha = Resultado("a", "grupos", False, 1, 2, False)
    falha_conhecida = Resultado("b", "grupos", False, 1, 2, True)
    passa_conhecida = Resultado("c", "grupos", True, 1, 1, True)
    texto = violacoes([falha, falha_conhecida, passa_conhecida])
    assert len(texto) == 2
    assert any("a" in t and "falhou" in t for t in texto)
    assert any("c" in t and "passou" in t for t in texto)


@pytest.mark.parametrize(
    ("conteudo", "trecho"),
    [
        ("{quebrado\n", "linha 1"),
        ('{"id": "x", "texto": "oi", "foo": 1}\n', "linha 1"),
        ('{"id": "x", "texto": "oi"}\n{"id": "x", "texto": "oi2"}\n', "linha 2"),
        ("", "vazio"),
        ('{"id": "x", "texto": "  "}\n', "linha 1"),
    ],
)
def test_carga_invalida(tmp_path: Path, conteudo: str, trecho: str) -> None:
    arquivo = tmp_path / "r.jsonl"
    arquivo.write_text(conteudo, encoding="utf-8")
    with pytest.raises(CorpusError) as erro:
        carregar_roteamento(arquivo)
    assert "r.jsonl" in str(erro.value) and trecho in str(erro.value)


def test_carga_valida_ignora_comentario_e_branco(tmp_path: Path) -> None:
    arquivo = tmp_path / "r.jsonl"
    linha = json.dumps({"id": "a", "texto": "oi", "grupos_incluem": ["web"]})
    arquivo.write_text(f"# comentário\n\n{linha}\n", encoding="utf-8")
    (caso,) = carregar_roteamento(arquivo)
    assert caso.grupos_incluem == ("web",)
    resp = tmp_path / "s.jsonl"
    resp.write_text(
        json.dumps({"id": "b", "resposta": "oi", "lacuna": False}) + "\n", encoding="utf-8"
    )
    assert carregar_respostas(resp)[0].lacuna is False


# --- CLI e relatório ------------------------------------------------------------------------------


def _corpus_minimo(pasta: Path, *, esperado_web: bool = True, conhecido: bool = False) -> None:
    rot = {
        "id": "a",
        "texto": "pesquise o câmbio",
        "grupos_incluem": ["web" if esperado_web else "context7"],
    }
    if conhecido:
        rot["conhecido"] = True
    (pasta / "roteamento.jsonl").write_text(json.dumps(rot) + "\n", encoding="utf-8")
    resp = {"id": "b", "resposta": "Não tenho ferramenta para isso.", "lacuna": True}
    (pasta / "respostas.jsonl").write_text(json.dumps(resp) + "\n", encoding="utf-8")


def test_formatar_relatorio_lista_detectores_e_falhas() -> None:
    from scripts.avaliar_chargar import formatar_relatorio

    resultados = [
        Resultado("a", "grupos", True, 1, 1, False),
        Resultado("b", "grupos", False, 1, 2, True),
        Resultado("c", "queixa", False, False, True, False),
    ]
    texto = formatar_relatorio(resumir(resultados), resultados)
    assert "grupos" in texto and "1/2" in texto
    assert "queixa" in texto and "fp=1" in texto
    assert "b" in texto and "c" in texto  # ids que falharam, conhecidos e regressões


def test_main_codigos_de_saida(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    from scripts.avaliar_chargar import main

    _corpus_minimo(tmp_path)
    assert main(["--corpus-dir", str(tmp_path)]) == 0
    _corpus_minimo(tmp_path, esperado_web=False)
    assert main(["--corpus-dir", str(tmp_path)]) == 1
    (tmp_path / "roteamento.jsonl").write_text("{quebrado\n", encoding="utf-8")
    assert main(["--corpus-dir", str(tmp_path)]) == 2
    assert "roteamento.jsonl" in capsys.readouterr().err


def test_main_grava_json(tmp_path: Path) -> None:
    from scripts.avaliar_chargar import main

    _corpus_minimo(tmp_path)
    saida = tmp_path / "out" / "r.json"
    assert main(["--corpus-dir", str(tmp_path), "--saida", str(saida)]) == 0
    dados = json.loads(saida.read_text(encoding="utf-8"))
    assert dados["resumo"]["grupos"]["total"] == 1 and dados["violacoes"] == []


@pytest.mark.parametrize(
    "linha",
    [
        {"id": "x", "texto": "oi", "conhecido": "nao"},
        {"id": "x", "texto": "oi", "historico": "false"},
        {"id": "x", "texto": "oi", "grupos_incluem": "web"},
        {"id": "x", "texto": "oi", "grupos_incluem": ["webb"]},
        {"id": "x", "texto": "oi", "grupos_excluem": ["context77"]},
        {"id": "x", "texto": "oi", "foco": "pc_abrir"},
        {"id": "x", "texto": "oi", "queixa": "sim"},
        {"id": "x", "texto": "oi", "conhecido": True},
    ],
)
def test_carga_rejeita_tipo_errado_e_conhecido_sem_nota(tmp_path: Path, linha: dict) -> None:
    arquivo = tmp_path / "r.jsonl"
    arquivo.write_text(json.dumps(linha) + "\n", encoding="utf-8")
    with pytest.raises(CorpusError) as erro:
        carregar_roteamento(arquivo)
    assert "linha 1" in str(erro.value)


def test_carga_respostas_rejeita_tipo_errado(tmp_path: Path) -> None:
    arquivo = tmp_path / "s.jsonl"
    linha = {"id": "x", "resposta": "oi", "ferramentas_rodadas": "pc_abrir"}
    arquivo.write_text(json.dumps(linha) + "\n", encoding="utf-8")
    with pytest.raises(CorpusError):
        carregar_respostas(arquivo)
