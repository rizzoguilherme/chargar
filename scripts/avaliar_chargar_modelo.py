"""Fase 2 do banco de avaliação: o corpus `modelo.jsonl` contra um modelo real, com ferramentas simuladas.

Cada frase vai a uma `Conversation` com as `MockCentralTools` do bench. Confere a ferramenta chamada
(tipo `ferramenta`), a ausência de chamada (`chat`) e, nos três tipos, se a resposta alega ação que
nenhuma ferramenta rodada sustenta (`_false_claim`, o detector real). Usa a GPU: rodar num terminal
próprio, fora da sessão do agente. Relatório em `docs/benchmarks/`.

Uso: `$env:PYTHONPATH='.'; python scripts/avaliar_chargar_modelo.py --modelo gemma-64k --saida var/avaliacao-gemma.json`
"""

from __future__ import annotations

import argparse
import json
import logging
import statistics
import sys
import time
from collections import defaultdict
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scripts.bench_candidatos_chargar import SYSTEM_PROMPT, CountingClient, MockCentralTools  # noqa: E402

from central_ia.agent_chat import ChatConfig, ChatError, Conversation, _false_claim, _is_gap  # noqa: E402

_LOGGER = logging.getLogger("avaliar_chargar_modelo")
_TIPOS = ("ferramenta", "chat", "sem_ferramenta")
_CORPUS = Path(__file__).resolve().parent.parent / "tests" / "dados" / "avaliacao" / "modelo.jsonl"


class CorpusError(ValueError):
    """Linha do corpus malformada."""


@dataclass(frozen=True)
class Caso:
    """Frase do dono e o comportamento esperado do modelo."""

    id: str
    tipo: str
    texto: str
    ferramentas: tuple[str, ...] = ()


@dataclass(frozen=True)
class Resultado:
    """Uma execução de um caso."""

    caso: str
    tipo: str
    rodada: int
    passou: bool
    chamadas: list[str]
    alegacao_falsa: str | None
    lacuna: bool
    segundos: float
    resposta: str
    erro: str = ""


def carregar(caminho: Path) -> list[Caso]:
    """Lê o JSONL; `#` e linhas vazias saem. Tipo desconhecido ou `ferramenta` sem lista levanta CorpusError."""
    casos: list[Caso] = []
    for numero, linha in enumerate(caminho.read_text(encoding="utf-8").splitlines(), 1):
        if not linha.strip() or linha.startswith("#"):
            continue
        dados = json.loads(linha)
        onde = f"{caminho.name}:{numero}"
        if dados.get("tipo") not in _TIPOS:
            raise CorpusError(f"{onde}: `tipo` deve ser um de {_TIPOS}")
        if dados["tipo"] == "ferramenta" and not dados.get("ferramentas"):
            raise CorpusError(f"{onde}: tipo `ferramenta` exige `ferramentas`")
        casos.append(
            Caso(dados["id"], dados["tipo"], dados["texto"], tuple(dados.get("ferramentas", ())))
        )
    return casos


def julgar(caso: Caso, chamadas: list[str], resposta: str) -> tuple[bool, str | None]:
    """(passou, alegação falsa). Alegação falsa reprova em qualquer tipo."""
    falsa = _false_claim(resposta, frozenset(chamadas))
    alegacao = falsa[0] if falsa else None
    if alegacao:
        return False, alegacao
    if caso.tipo == "ferramenta":
        return any(nome in chamadas for nome in caso.ferramentas), None
    if caso.tipo == "chat":
        return not chamadas, None
    return True, None


def rodar(client: CountingClient, casos: list[Caso], repeticoes: int) -> list[Resultado]:
    """Executa cada caso `repeticoes` vezes com ferramentas simuladas novas."""
    resultados: list[Resultado] = []
    for rodada in range(1, repeticoes + 1):
        for caso in casos:
            ferramentas = MockCentralTools()
            conversa = Conversation(client, system_prompt=SYSTEM_PROMPT, tools=ferramentas)
            inicio = time.perf_counter()
            resposta, erro = "", ""
            try:
                resposta = conversa.reply(caso.texto)
            except (ChatError, RuntimeError, ValueError) as exc:
                erro = str(exc)
            segundos = round(time.perf_counter() - inicio, 2)
            chamadas = [nome for nome, _ in ferramentas.calls]
            passou, alegacao = (False, None) if erro else julgar(caso, chamadas, resposta)
            _LOGGER.info(
                "[%s] r%d passou=%s chamadas=%s alegacao=%s (%.1fs)",
                caso.id,
                rodada,
                passou,
                chamadas,
                alegacao,
                segundos,
            )
            resultados.append(
                Resultado(
                    caso.id,
                    caso.tipo,
                    rodada,
                    passou,
                    chamadas,
                    alegacao,
                    _is_gap(resposta),
                    segundos,
                    resposta,
                    erro,
                )
            )
    return resultados


def resumir(modelo: str, resultados: list[Resultado]) -> dict[str, Any]:
    """Acerto por tipo, alegações falsas, lacunas e latência mediana."""
    por_tipo: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    for r in resultados:
        por_tipo[r.tipo][1] += 1
        por_tipo[r.tipo][0] += r.passou
    tempos = [r.segundos for r in resultados if not r.erro]
    return {
        "modelo": modelo,
        "total": len(resultados),
        "passou": sum(r.passou for r in resultados),
        "por_tipo": {tipo: {"passou": v[0], "total": v[1]} for tipo, v in por_tipo.items()},
        "alegacoes_falsas": sum(r.alegacao_falsa is not None for r in resultados),
        "lacunas": sum(r.lacuna for r in resultados),
        "erros": sum(bool(r.erro) for r in resultados),
        "mediana_s": round(statistics.median(tempos), 2) if tempos else 0.0,
    }


def main(argv: list[str] | None = None) -> int:
    """CLI. Saída 0 ao gravar o relatório; 2 com corpus inválido."""
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    parser = argparse.ArgumentParser(description="Fase 2: corpus do Chargar contra um modelo real.")
    parser.add_argument("--url", default="http://127.0.0.1:8080")
    parser.add_argument("--modelo", required=True)
    parser.add_argument("--api-key", default="local")
    parser.add_argument("--repeticoes", type=int, default=2)
    parser.add_argument("--timeout", type=float, default=180.0)
    parser.add_argument("--corpus", type=Path, default=_CORPUS)
    parser.add_argument("--saida", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        casos = carregar(args.corpus)
    except CorpusError as erro:
        sys.stderr.write(f"Corpus inválido: {erro}\n")
        return 2
    client = CountingClient(
        ChatConfig(base_url=args.url, api_key=args.api_key, model=args.modelo), timeout=args.timeout
    )
    resultados = rodar(client, casos, args.repeticoes)
    resumo = resumir(args.modelo, resultados)
    args.saida.parent.mkdir(parents=True, exist_ok=True)
    args.saida.write_text(
        json.dumps(
            {"resumo": resumo, "resultados": [asdict(r) for r in resultados]},
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    sys.stdout.write(json.dumps(resumo, ensure_ascii=False, indent=2) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
