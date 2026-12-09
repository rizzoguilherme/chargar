"""Corretor do conjunto sintético de OCR: compara as respostas de um modelo com o gabarito e resume as métricas."""

import json
import re
import sys
from pathlib import Path

PASS_EXACT = (
    0.95  # critério sugerido em docs/plano-testes-por-funcao.md: acerto exato mínimo em A e B
)


def normalize(value: object) -> str:
    """Texto sem espaços repetidos nas pontas e no meio; acentos e pontuação são mantidos."""
    return re.sub(r"\s+", " ", str(value)).strip()


def cer(expected: str, got: str) -> float:
    """Taxa de erro de caracteres: distância de edição dividida pelo tamanho do esperado."""
    a, b = normalize(expected), normalize(got)
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1] / max(len(a), 1)


def parse_answer(raw: str) -> dict | str:
    """Extrai o JSON da resposta (mesmo dentro de cerca de código); sem JSON, devolve o texto puro."""
    start, end = raw.find("{"), raw.rfind("}")
    if start != -1 and end > start:
        try:
            parsed = json.loads(raw[start : end + 1])
        except ValueError:
            return raw
        if isinstance(parsed, dict):
            return parsed
    return raw


def score_form(expected: dict, got: dict) -> dict:
    """Campos exatos e campos inventados (chaves que não existem no gabarito)."""
    fields = got.get("campos", got)
    fields = fields if isinstance(fields, dict) else {}
    exact = sum(normalize(fields.get(k, "")) == normalize(v) for k, v in expected["campos"].items())
    return {
        "itens": len(expected["campos"]),
        "exatos": exact,
        "inventados": sum(k not in expected["campos"] for k in fields),
    }


def score_table(expected: dict, got: dict) -> dict:
    """Células exatas (cabeçalho e linhas, por posição) e células a mais que o gabarito."""
    want = [expected["cabecalho"], *expected["linhas"]]
    rows = [got.get("cabecalho", [])] + list(got.get("linhas", []))
    rows = [r if isinstance(r, list) else [] for r in rows]
    total = sum(len(r) for r in want)
    exact = sum(
        normalize(rows[i][j]) == normalize(cell)
        for i, row in enumerate(want)
        if i < len(rows)
        for j, cell in enumerate(row)
        if j < len(rows[i])
    )
    return {
        "itens": total,
        "exatos": exact,
        "inventados": max(sum(len(r) for r in rows) - total, 0),
    }


def score_text(expected: dict, got: dict | str) -> dict:
    """CER do texto reconhecido contra o parágrafo esperado."""
    text = got.get("texto", "") if isinstance(got, dict) else got
    return {"itens": 1, "exatos": 0, "inventados": 0, "cer": cer(expected["texto"], str(text))}


def score_item(expected: dict, got: dict | str | None) -> dict:
    """Pontua uma imagem pelo tipo do gabarito; resposta ausente conta como tudo errado."""
    kind = "campos" if "campos" in expected else "linhas" if "linhas" in expected else "texto"
    if got is None:
        base = {"campos": score_form, "linhas": score_table, "texto": score_text}[kind]
        empty = {"campos": {}, "linhas": {"cabecalho": [], "linhas": []}, "texto": {"texto": ""}}[
            kind
        ]
        return {**base(expected, empty), "ausente": True}
    if kind == "texto":
        return score_text(expected, got)
    if not isinstance(got, dict):
        got = {}
    return (score_form if kind == "campos" else score_table)(expected, got)


def evaluate(truth: dict, answers_dir: Path) -> dict:
    """Resume por grupo (A–D): acerto exato, inventados, CER médio e imagens sem resposta."""
    groups: dict[str, dict] = {}
    for name, expected in sorted(truth.items()):
        raw = None
        for suffix in (".json", ".txt"):
            path = answers_dir / f"{name}{suffix}"
            if path.exists():
                raw = path.read_text(encoding="utf-8", errors="ignore")
                break
        result = score_item(expected, None if raw is None else parse_answer(raw))
        g = groups.setdefault(
            expected["grupo"],
            {"imagens": 0, "itens": 0, "exatos": 0, "inventados": 0, "ausentes": 0, "cers": []},
        )
        g["imagens"] += 1
        g["itens"] += result["itens"] if "cer" not in result else 0
        g["exatos"] += result["exatos"]
        g["inventados"] += result["inventados"]
        g["ausentes"] += bool(result.get("ausente"))
        if "cer" in result:
            g["cers"].append(result["cer"])
    for g in groups.values():
        cers = g.pop("cers")
        g["acerto_exato"] = round(g["exatos"] / g["itens"], 4) if g["itens"] else None
        g["cer_medio"] = round(sum(cers) / len(cers), 4) if cers else None
    return groups


def verdict(groups: dict) -> bool:
    """Critério sugerido: acerto exato ≥ 95% em A e B e nenhum campo inventado."""
    core = [groups[k] for k in ("A", "B") if k in groups]
    return bool(core) and all(
        g["acerto_exato"] is not None and g["acerto_exato"] >= PASS_EXACT and g["inventados"] == 0
        for g in core
    )


def main(argv: list[str]) -> int:
    """CLI: `GABARITO.json PASTA_DE_RESPOSTAS`; as respostas são `<id>.json` ou `<id>.txt`."""
    if len(argv) != 2:
        sys.stdout.write(main.__doc__ + "\n")
        return 2
    truth = json.loads(Path(argv[0]).read_text(encoding="utf-8"))
    groups = evaluate(truth, Path(argv[1]))
    for name, g in groups.items():
        sys.stdout.write(f"{name}: {json.dumps(g, ensure_ascii=False)}\n")
    ok = verdict(groups)
    sys.stdout.write(
        f"criterio (A e B >= {PASS_EXACT:.0%}, sem inventados): {'APROVADO' if ok else 'REPROVADO'}\n"
    )
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
