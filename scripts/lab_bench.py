"""Provas de qualidade do benchmark de modelos: raciocínio em pt-BR e "dois saltos" com distratores.

Itens sintéticos, determinísticos (semente fixa) e com resposta verificável. O modelo é chamado em
`/v1/chat/completions` com `temperature` 0 e semente fixa.
"""

from __future__ import annotations

import argparse
import http.client
import json
import random
import re
import time
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

_NOMES = [
    "Marina",
    "Rafael",
    "Beatriz",
    "Caio",
    "Helena",
    "Otávio",
    "Lívia",
    "Davi",
    "Sofia",
    "Pedro",
]
_CIDADES = ["Curitiba", "Recife", "Manaus", "Natal", "Goiânia", "Belém", "Vitória", "Maceió"]


@dataclass(frozen=True)
class Item:
    """Uma pergunta e a resposta esperada (texto curto)."""

    pergunta: str
    resposta: str


def itens_raciocinio(n: int = 30) -> list[Item]:
    """Problemas de aritmética e lógica em português, com resposta numérica ou nominal."""
    rng = random.Random(42)  # noqa: S311 - semente fixa, não é criptografia
    itens: list[Item] = []
    for i in range(n):
        a, b, c = rng.randint(3, 15), rng.randint(2, 9), rng.randint(5, 40)
        nome = _NOMES[i % len(_NOMES)]
        molde = i % 5
        if molde == 0:
            q = f"{nome} comprou {a} cadernos a R$ {b} cada e uma caneta de R$ {c}. Quanto gastou no total? Responda só o número."
            r = str(a * b + c)
        elif molde == 1:
            q = f"{nome} tem {a + b} anos, {b} anos a mais que o irmão. Quantos anos tem o irmão? Responda só o número."
            r = str(a)
        elif molde == 2:
            q = f"Um trem anda {a * 10} km por hora. Em {b} horas, quantos km percorre? Responda só o número."
            r = str(a * 10 * b)
        elif molde == 3:
            q = f"{nome} é mais alta que Rui, e Rui é mais alto que Ana. Quem é a mais baixa dos três? Responda só o nome."
            r = "Ana"
        else:
            q = f"Em uma sequência, cada número é o anterior mais {b}. Se o primeiro é {a}, qual é o quinto? Responda só o número."
            r = str(a + 4 * b)
        itens.append(Item(q, r))
    return itens


def itens_dois_saltos(n: int = 30, chars: int = 8000) -> list[Item]:
    """Pergunta que exige ligar dois trechos distantes entre distratores, até ~`chars` caracteres."""
    rng = random.Random(7)  # noqa: S311
    itens: list[Item] = []
    for i in range(n):
        projeto, codigo = f"Projeto{i:02d}", f"ZX{rng.randint(1000, 9999)}"
        resp = _NOMES[i % len(_NOMES)]
        fatos = [
            f"O código interno do {projeto} é {codigo}.",
            f"O responsável pelo projeto de código {codigo} é {resp}.",
        ]
        ruido = []
        while sum(len(x) + 1 for x in ruido) < chars - 400:
            ruido.append(
                f"Memorando {rng.randint(1, 99999)}: {rng.choice(_NOMES)} viajou para "
                f"{rng.choice(_CIDADES)} e voltou na semana {rng.randint(1, 52)}."
            )
        for fato in fatos:
            ruido.insert(rng.randint(0, len(ruido)), fato)
        texto = "\n".join(ruido)
        pergunta = f"{texto}\nPergunta: quem é o responsável pelo {projeto}? Responda só o nome."
        itens.append(Item(pergunta, resp))
    return itens


def _limpa(texto: str) -> str:
    sem_acento = unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9,]", " ", sem_acento.lower())


def acertou(resposta: str, esperado: str) -> bool:
    """Verdadeiro se a resposta esperada aparece como palavra inteira na resposta do modelo."""
    return re.search(rf"\b{re.escape(_limpa(esperado).strip())}\b", _limpa(resposta)) is not None


def perguntar(base_url: str, pergunta: str, modelo: str = "x", max_tokens: int = 64) -> str:
    """Uma chamada determinística (temperature 0, seed 0) ao llama-server."""
    destino = urlsplit(base_url)
    corpo: dict[str, Any] = {
        "model": modelo,
        "messages": [{"role": "user", "content": pergunta}],
        "temperature": 0,
        "seed": 0,
        "max_tokens": max_tokens,
        "stream": False,
    }
    conexao = http.client.HTTPConnection(destino.netloc, timeout=1800)
    try:
        conexao.request(
            "POST", "/v1/chat/completions", json.dumps(corpo), {"Content-Type": "application/json"}
        )
        dados = json.loads(conexao.getresponse().read())
    finally:
        conexao.close()
    return str(dados["choices"][0]["message"].get("content") or "")


def main() -> None:
    """Executa uma prova e acrescenta um registro por item em JSONL."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prova", choices=["raciocinio", "saltos"], required=True)
    parser.add_argument("--chars", type=int, default=8000)
    parser.add_argument("--base-url", default="http://127.0.0.1:8080")
    parser.add_argument("--n", type=int, default=0, help="usa só os N primeiros itens (0 = todos)")
    parser.add_argument("--rotulo", required=True)
    parser.add_argument("--saida", type=Path, required=True)
    args = parser.parse_args()
    itens = (
        itens_raciocinio() if args.prova == "raciocinio" else itens_dois_saltos(chars=args.chars)
    )
    itens = itens[: args.n or None]
    args.saida.parent.mkdir(parents=True, exist_ok=True)
    with args.saida.open("a", encoding="utf-8") as arquivo:
        for indice, item in enumerate(itens):
            inicio = time.perf_counter()
            resposta = perguntar(
                args.base_url, item.pergunta, max_tokens=64 if args.prova == "saltos" else 400
            )
            registro = {
                "rotulo": args.rotulo,
                "prova": args.prova,
                "chars": args.chars,
                "item": indice,
                "acertou": acertou(resposta, item.resposta),
                "esperado": item.resposta,
                "resposta": resposta[:300],
                "segundos": round(time.perf_counter() - inicio, 1),
            }
            arquivo.write(json.dumps(registro, ensure_ascii=False) + "\n")
            arquivo.flush()


if __name__ == "__main__":
    main()
