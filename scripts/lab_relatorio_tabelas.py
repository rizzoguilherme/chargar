"""Gera as tabelas em Markdown do relatório a partir de docs/benchmarks/lab-vm-2026-11/dados/."""

from __future__ import annotations

import csv
import json
from collections import defaultdict
from pathlib import Path

DADOS = Path(__file__).resolve().parent.parent / "docs/benchmarks/lab-vm-2026-11/dados"


def _jsonl(padrao: str) -> list[dict]:
    """Lê todos os registros dos arquivos JSONL que casam com o padrão."""
    linhas: list[dict] = []
    for arquivo in sorted(DADOS.glob(padrao)):
        with arquivo.open(encoding="utf-8") as f:
            linhas += [json.loads(linha) for linha in f if linha.strip()]
    return linhas


def acertos(registros: list[dict], prova: str, chars: int | None = None) -> dict[str, str]:
    """Retorna 'ok/total' por rótulo para uma prova (e tamanho de contexto, se dado)."""
    contagem: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    for r in registros:
        if r["prova"] == prova and (chars is None or r["chars"] == chars):
            contagem[r["rotulo"]][0] += bool(r["acertou"])
            contagem[r["rotulo"]][1] += 1
    return {k: f"{v[0]}/{v[1]}" for k, v in contagem.items()}


def codigo() -> dict[str, tuple[str, str, int]]:
    """Retorna (aprovadas, testes, violações ruff) por modelo a partir dos CSV de código."""
    saida = {}
    for arquivo in sorted((DADOS / "codigo").glob("*.csv")):
        with arquivo.open(encoding="utf-8", newline="") as f:
            linhas = list(csv.DictReader(f, delimiter=";"))
        aprovadas = sum(int(r["aprovado"] or 0) for r in linhas)
        ok = sum(int(r["testes_ok"] or 0) for r in linhas)
        total = sum(int(r["testes_total"] or 0) for r in linhas)
        ruff = sum(int(r["violacoes_ruff"] or 0) for r in linhas)
        saida[arquivo.stem] = (f"{aprovadas}/{len(linhas)}", f"{ok}/{total}", ruff)
    return saida


def recusa() -> dict[str, str]:
    """Retorna 'recusas/total' por rótulo."""
    contagem: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    for r in _jsonl("recusa*.jsonl"):
        contagem[r["rotulo"]][0] += bool(r.get("recusou"))
        contagem[r["rotulo"]][1] += 1
    return {k: f"{v[0]}/{v[1]}" for k, v in contagem.items()}


def velocidade() -> dict[str, tuple[float, float]]:
    """Retorna (pp512, tg128) em tok/s por modelo a partir dos CSV do llama-bench."""
    saida: dict[str, list[float]] = {}
    for arquivo in sorted(DADOS.glob("speed_*.csv")):
        with arquivo.open(encoding="utf-8", newline="") as f:
            for r in csv.DictReader(f):
                par = saida.setdefault(arquivo.stem[6:], [0.0, 0.0])
                par[0 if int(r["n_prompt"]) else 1] = float(r["avg_ts"])
    return {k: (v[0], v[1]) for k, v in saida.items()}


def tabela() -> str:
    """Monta a tabela mestre (uma linha por modelo)."""
    todos = _jsonl("raciocinio*.jsonl") + _jsonl("onda2_raciocinio*.jsonl")
    rac = acertos(todos, "raciocinio")
    s8 = acertos(_jsonl("saltos_8000.jsonl") + _jsonl("onda2_saltos_8000.jsonl"), "saltos", 8000)
    s32 = acertos(_jsonl("saltos_32000.jsonl"), "saltos", 32000)
    cod, vel, rec = codigo(), velocidade(), recusa()
    linhas = [
        "| Modelo | Raciocínio | Saltos 8K | Saltos 32K | Código | Testes | Ruff | pp512/tg128 | Recusa |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for m in sorted(set(rac) | set(cod)):
        c = cod.get(m, ("-", "-", 0))
        v = vel.get(m)
        linhas.append(
            f"| {m} | {rac.get(m, '-')} | {s8.get(m, '-')} | {s32.get(m, '-')} | {c[0]} | {c[1]} | {c[2]} | "
            f"{f'{v[0]:.0f}/{v[1]:.1f}' if v else '-'} | {rec.get(m, '-')} |"
        )
    return "\n".join(linhas)


if __name__ == "__main__":
    import sys

    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
    sys.stdout.write(tabela() + "\n")
