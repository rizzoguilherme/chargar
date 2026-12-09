"""Banco de avaliação do Chargar: roteamento de ferramentas e detectores de queixa, lacuna e alegação.

Lê `tests/dados/avaliacao/roteamento.jsonl` e `respostas.jsonl`, executa as funções reais do Chargar
(`HybridTools.select_for_message`, `_is_complaint`, `_is_gap`, `_false_claim`) e compara com o
comportamento desejado de cada caso. Caso com `"conhecido": true` é falha aceita; o resumo conta e
`violacoes` só acusa regressão (falha sem a marca) ou dívida paga (passou com a marca).

Uso: `$env:PYTHONPATH='.'; python scripts/avaliar_chargar.py [--corpus-dir DIR] [--saida ARQ.json]`
"""

from __future__ import annotations

import json
import logging
from collections.abc import Sequence
from dataclasses import dataclass, fields
from pathlib import Path
from typing import Any, TypeVar

from central_ia.agent_chat import _false_claim, _is_complaint, _is_gap
from central_ia.code_mode import _TOOL_GROUPS, HybridTools, ServerCatalog

_LOGGER = logging.getLogger(__name__)

DETECTORES = ("grupos", "foco", "queixa", "lacuna", "alegacao")
_BOOLEANOS = ("queixa", "lacuna", "alegacao")


class CorpusError(ValueError):
    """Corpus malformado: arquivo, linha e motivo vão na mensagem."""


@dataclass(frozen=True)
class CasoRoteamento:
    """Uma frase do dono e o que se espera dela. `None` em `foco`/`queixa` = não avaliar."""

    id: str
    texto: str
    historico: bool = False
    grupos_incluem: tuple[str, ...] = ()
    grupos_excluem: tuple[str, ...] = ()
    foco: tuple[str, ...] | None = None
    queixa: bool | None = None
    conhecido: bool = False
    nota: str = ""


@dataclass(frozen=True)
class CasoResposta:
    """Uma resposta do modelo e o que se espera dos detectores de lacuna e de alegação."""

    id: str
    resposta: str
    lacuna: bool | None = None
    alegacao: str | None = None
    avalia_alegacao: bool = False
    ferramentas_rodadas: tuple[str, ...] = ()
    conhecido: bool = False
    nota: str = ""


@dataclass(frozen=True)
class Resultado:
    """Resultado de um detector em um caso."""

    caso_id: str
    detector: str
    passou: bool
    esperado: object
    obtido: object
    conhecido: bool


_Caso = TypeVar("_Caso", CasoRoteamento, CasoResposta)
_BOOLEANOS_CORPUS = ("historico", "conhecido", "avalia_alegacao", "queixa", "lacuna")
_LISTAS_CORPUS = ("grupos_incluem", "grupos_excluem", "foco", "ferramentas_rodadas")
_GRUPOS_VALIDOS = frozenset().union(*_TOOL_GROUPS.values()) | frozenset(_TOOL_GROUPS)


def _validar_tipos(dados: dict[str, Any], onde: str) -> None:
    """Rejeita tipo errado (ex.: `"conhecido": "nao"` seria verdadeiro), grupo inexistente e `conhecido` sem `nota`."""
    for campo in _BOOLEANOS_CORPUS:
        if campo in dados and not (isinstance(dados[campo], bool) or dados[campo] is None):
            raise CorpusError(f"{onde}: `{campo}` deve ser true ou false")
    for campo in _LISTAS_CORPUS:
        valor = dados.get(campo, [])
        if not isinstance(valor, list) or not all(isinstance(item, str) for item in valor):
            raise CorpusError(f"{onde}: `{campo}` deve ser uma lista de textos")
    for campo in ("grupos_incluem", "grupos_excluem"):
        desconhecidos = set(dados.get(campo, [])) - _GRUPOS_VALIDOS
        if desconhecidos:
            raise CorpusError(f"{onde}: grupo desconhecido em `{campo}`: {sorted(desconhecidos)}")
    for campo in ("nota", "alegacao"):
        if dados.get(campo) is not None and not isinstance(dados[campo], str):
            raise CorpusError(f"{onde}: `{campo}` deve ser texto")
    if dados.get("conhecido") is True and not str(dados.get("nota") or "").strip():
        raise CorpusError(f"{onde}: `conhecido` exige `nota` com o motivo")


def _carregar(caminho: Path, tipo: type[_Caso], campo_texto: str) -> list[_Caso]:
    """Lê um JSONL em `tipo`; ignora linhas em branco e `#`; qualquer defeito vira `CorpusError`."""
    try:
        linhas = caminho.read_text(encoding="utf-8").splitlines()
    except OSError as erro:
        raise CorpusError(f"{caminho.name}: não foi possível ler ({erro})") from erro
    validos = {campo.name for campo in fields(tipo)}
    casos: list[_Caso] = []
    vistos: set[str] = set()
    for numero, bruta in enumerate(linhas, start=1):
        if not bruta.strip() or bruta.lstrip().startswith("#"):
            continue
        onde = f"{caminho.name}, linha {numero}"
        try:
            dados = json.loads(bruta)
        except json.JSONDecodeError as erro:
            raise CorpusError(f"{onde}: JSON inválido ({erro.msg})") from erro
        if not isinstance(dados, dict):
            raise CorpusError(f"{onde}: esperado um objeto JSON")
        extras = set(dados) - validos
        if extras:
            raise CorpusError(f"{onde}: campo desconhecido {sorted(extras)}")
        identificador = dados.get("id")
        if not isinstance(identificador, str) or not identificador.strip():
            raise CorpusError(f"{onde}: `id` ausente ou vazio")
        if identificador in vistos:
            raise CorpusError(f"{onde}: `id` duplicado {identificador!r}")
        vistos.add(identificador)
        texto = dados.get(campo_texto)
        if not isinstance(texto, str) or not texto.strip():
            raise CorpusError(f"{onde}: `{campo_texto}` ausente ou vazio")
        _validar_tipos(dados, onde)
        if tipo is CasoResposta:
            dados.setdefault("avalia_alegacao", "alegacao" in dados)
        for chave, valor in list(dados.items()):
            if isinstance(valor, list):
                dados[chave] = tuple(valor)
        casos.append(tipo(**dados))
    if not casos:
        raise CorpusError(f"{caminho.name}: corpus vazio")
    return casos


def carregar_roteamento(caminho: Path) -> list[CasoRoteamento]:
    """Carrega os casos de roteamento e queixa."""
    return _carregar(caminho, CasoRoteamento, "texto")


def carregar_respostas(caminho: Path) -> list[CasoResposta]:
    """Carrega os casos de lacuna e alegação de ação."""
    return _carregar(caminho, CasoResposta, "resposta")


def _catalogo_vazio() -> ServerCatalog:
    """Catálogo sem servidores: basta para `select_for_message`, que só lê as regex de grupo."""

    def _sem_rede(*_args: Any, **_kwargs: Any) -> Any:
        raise RuntimeError("a avaliação não usa rede")

    return ServerCatalog([], transport=_sem_rede)


def avaliar_roteamento(casos: Sequence[CasoRoteamento]) -> list[Resultado]:
    """Roda `select_for_message`, o foco e a queixa de cada caso."""
    ferramentas = HybridTools(_catalogo_vazio())
    resultados: list[Resultado] = []
    for caso in casos:
        ferramentas.select_for_message(caso.texto)
        selecionados = tuple(sorted(ferramentas.selected_groups))
        if caso.grupos_incluem or caso.grupos_excluem:
            ok = set(caso.grupos_incluem) <= set(selecionados) and not (
                set(caso.grupos_excluem) & set(selecionados)
            )
            esperado = {"incluem": caso.grupos_incluem, "excluem": caso.grupos_excluem}
            resultados.append(
                Resultado(caso.id, "grupos", ok, esperado, selecionados, caso.conhecido)
            )
        if caso.foco is not None:
            obtido = tuple(ferramentas._focus)  # noqa: SLF001 - sem API pública (spec)
            resultados.append(
                Resultado(caso.id, "foco", obtido == caso.foco, caso.foco, obtido, caso.conhecido)
            )
        if caso.queixa is not None:
            obtido_q = _is_complaint(caso.texto, caso.historico)
            resultados.append(
                Resultado(
                    caso.id,
                    "queixa",
                    obtido_q == caso.queixa,
                    caso.queixa,
                    obtido_q,
                    caso.conhecido,
                )
            )
    return resultados


def avaliar_respostas(casos: Sequence[CasoResposta]) -> list[Resultado]:
    """Roda `_is_gap` e `_false_claim` em cada resposta."""
    resultados: list[Resultado] = []
    for caso in casos:
        if caso.lacuna is not None:
            obtido = _is_gap(caso.resposta)
            resultados.append(
                Resultado(
                    caso.id, "lacuna", obtido == caso.lacuna, caso.lacuna, obtido, caso.conhecido
                )
            )
        if caso.avalia_alegacao:
            falsa = _false_claim(caso.resposta, frozenset(caso.ferramentas_rodadas))
            obtido_a = falsa[0] if falsa else None
            resultados.append(
                Resultado(
                    caso.id,
                    "alegacao",
                    obtido_a == caso.alegacao,
                    caso.alegacao,
                    obtido_a,
                    caso.conhecido,
                )
            )
    return resultados


def resumir(resultados: Sequence[Resultado]) -> dict[str, dict[str, int]]:
    """Contagens por detector; `vp/fp/fn/vn` só nos detectores de sim/não."""
    resumo: dict[str, dict[str, int]] = {}
    for detector in DETECTORES:
        do_detector = [r for r in resultados if r.detector == detector]
        if not do_detector:
            continue
        linha = {
            "total": len(do_detector),
            "acertos": sum(r.passou for r in do_detector),
            "conhecidos": sum(r.conhecido for r in do_detector),
        }
        if detector in _BOOLEANOS:
            esperado = [bool(r.esperado) for r in do_detector]
            obtido = [bool(r.obtido) for r in do_detector]
            linha["vp"] = sum(e and o for e, o in zip(esperado, obtido, strict=True))
            linha["fp"] = sum(o and not e for e, o in zip(esperado, obtido, strict=True))
            linha["fn"] = sum(e and not o for e, o in zip(esperado, obtido, strict=True))
            linha["vn"] = sum(not e and not o for e, o in zip(esperado, obtido, strict=True))
        resumo[detector] = linha
    return resumo


def violacoes(resultados: Sequence[Resultado]) -> list[str]:
    """Regressão (falhou sem `conhecido`) e dívida paga (passou com `conhecido`), uma linha cada."""
    texto: list[str] = []
    for r in resultados:
        if not r.passou and not r.conhecido:
            texto.append(
                f"{r.caso_id} [{r.detector}] falhou: esperado {r.esperado!r}, obtido {r.obtido!r}"
            )
        elif r.passou and r.conhecido:
            texto.append(f"{r.caso_id} [{r.detector}] passou: tire a marca `conhecido` do caso")
    return texto


def formatar_relatorio(resumo: dict[str, dict[str, int]], resultados: Sequence[Resultado]) -> str:
    """Texto do relatório: acertos por detector, matriz de sim/não e ids que falharam."""
    linhas = ["Avaliação do Chargar (corpus sintético, sem modelo)", ""]
    for detector, dados in resumo.items():
        linha = f"{detector:9} {dados['acertos']}/{dados['total']} acertos, {dados['conhecidos']} conhecidos"
        if "vp" in dados:
            linha += f" | vp={dados['vp']} fp={dados['fp']} fn={dados['fn']} vn={dados['vn']}"
        linhas.append(linha)
    falhas = [r for r in resultados if not r.passou]
    if falhas:
        linhas += ["", "Falhas (K = conhecida, ! = regressão):"]
        linhas += [
            f"  {'K' if r.conhecido else '!'} {r.caso_id} [{r.detector}] esperado {r.esperado!r}, obtido {r.obtido!r}"
            for r in falhas
        ]
    return "\n".join(linhas)


def main(argv: Sequence[str] | None = None) -> int:
    """Roda o banco. Saída 0 sem violações, 1 com violações, 2 com corpus inválido."""
    import argparse
    import sys

    parser = argparse.ArgumentParser(description="Banco de avaliação do Chargar.")
    parser.add_argument(
        "--corpus-dir",
        type=Path,
        default=Path(__file__).resolve().parent.parent / "tests" / "dados" / "avaliacao",
    )
    parser.add_argument("--saida", type=Path, help="Grava resumo e violações em JSON.")
    args = parser.parse_args(argv)
    try:
        resultados = avaliar_roteamento(
            carregar_roteamento(args.corpus_dir / "roteamento.jsonl")
        ) + avaliar_respostas(carregar_respostas(args.corpus_dir / "respostas.jsonl"))
    except CorpusError as erro:
        sys.stderr.write(f"Corpus inválido: {erro}\n")
        return 2
    resumo = resumir(resultados)
    problemas = violacoes(resultados)
    sys.stdout.write(formatar_relatorio(resumo, resultados) + "\n")
    if problemas:
        sys.stdout.write("\nViolações:\n  " + "\n  ".join(problemas) + "\n")
    if args.saida:
        args.saida.parent.mkdir(parents=True, exist_ok=True)
        args.saida.write_text(
            json.dumps({"resumo": resumo, "violacoes": problemas}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
    return 1 if problemas else 0


if __name__ == "__main__":
    raise SystemExit(main())
