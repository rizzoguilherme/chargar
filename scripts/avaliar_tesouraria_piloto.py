"""Bateria de avaliação do piloto RAG da Tesouraria (16 perguntas sobre as 4 cartilhas).

Mede Recall@5 e MRR sobre `tesouraria.sqlite3` para `2.2`, `4.3`, `8.1` e `Retenção de Tributos`,
cobrindo consultas literais, contas contábeis, tabelas tributárias e cruzamentos multi-norma.
"""

from __future__ import annotations

import argparse
import os
import sys
from dataclasses import dataclass
from pathlib import Path

from central_ia.rag import http_embedder, http_reranker
from central_ia.tesouraria_rag import TesourariaIndex


@dataclass(frozen=True)
class GoldenQuestion:
    """Caso de avaliação com documento esperado e termos-chave que devem aparecer no trecho."""

    query: str
    expected_doc: str
    expected_terms: tuple[str, ...]
    category: str


PILOT_QUESTIONS: tuple[GoldenQuestion, ...] = (
    # 2.2 Execução Financeira
    GoldenQuestion(
        "Para que serve o SIAFI Operacional e a transação ATUUG?", "2.2", ("ATUUG", "SIAFI"), "2.2"
    ),
    GoldenQuestion(
        "Qual a diferença entre SIGA e SISGRU na gestão de receitas da UG?",
        "2.2",
        ("SIGA", "SISGRU"),
        "2.2",
    ),
    GoldenQuestion(
        "Qual sistema é usado para gestão de custos da UG e qual a norma EB10?",
        "2.2",
        ("SIC", "EB10"),
        "2.2",
    ),
    GoldenQuestion(
        "Qual o papel do CGCFEx de apoio para o Encarregado do Setor Financeiro?",
        "2.2",
        ("CGCFEx",),
        "2.2",
    ),
    # 4.3 Encerramento do Exercício Financeiro
    GoldenQuestion(
        "Pode emitir GRU na última semana de dezembro no encerramento do exercício?",
        "4.3",
        ("GRU", "dezembro"),
        "4.3",
    ),
    GoldenQuestion(
        "Como cancelar compromissos pendentes na GERCOMP segundo a Macrofunção 02.03.18?",
        "4.3",
        ("GERCOMP", "CONDH"),
        "4.3",
    ),
    GoldenQuestion(
        "O que indica saldo na conta 11311.02.00 no encerramento do exercício?",
        "4.3",
        ("11311.02.00", "suprimento"),
        "4.3",
    ),
    GoldenQuestion(
        "Até que horas assinar Ordens de Pagamento no dia 30 DEZ 26 e qual conta de DARF zerar?",
        "4.3",
        ("14 horas", "21881.01.32"),
        "4.3",
    ),
    # 8.1 Conformidade dos Registros de Gestão
    GoldenQuestion(
        "Qual a finalidade do controle preventivo exercido pelo ECRG?",
        "8.1",
        ("ECRG", "preventivo"),
        "8.1",
    ),
    GoldenQuestion(
        "Qual Macrofunção SIAFI define a conformidade dos registros de gestão?",
        "8.1",
        ("02.03.14",),
        "8.1",
    ),
    GoldenQuestion(
        "Como a conformidade dos registros de gestão subsidia a conformidade contábil?",
        "8.1",
        ("02.03.15", "contábil"),
        "8.1",
    ),
    GoldenQuestion(
        "A conformidade dos registros de gestão ocorre de forma concomitante aos atos?",
        "8.1",
        ("concomitante",),
        "8.1",
    ),
    # Retenção de Tributos na Fonte
    GoldenQuestion(
        "Qual a diferença entre isenção tributária e quem tem competência para concedê-la?",
        "Retencao-de-Tributos-na-Fonte",
        ("isenção", "legislativo"),
        "tributos",
    ),
    GoldenQuestion(
        "Qual a alíquota e código de receita para serviços de vigilância e limpeza na retenção?",
        "Retencao-de-Tributos-na-Fonte",
        ("vigilância", "limpeza"),
        "tributos",
    ),
    GoldenQuestion(
        "Como funciona a base de cálculo e alíquotas do INSS para contratação de PJ e PF?",
        "Retencao-de-Tributos-na-Fonte",
        ("INSS",),
        "tributos",
    ),
    GoldenQuestion(
        "Qual instrução normativa RFB regula as retenções de IR, CSLL, COFINS e PIS/PASEP?",
        "Retencao-de-Tributos-na-Fonte",
        ("1.234",),
        "tributos",
    ),
)


def evaluate(db_path: Path, embed_url: str = "", rerank_url: str = "", k: int = 5) -> int:
    """Executa as 16 perguntas contra *db_path* e imprime Recall@k e MRR."""
    embed = http_embedder(embed_url) if embed_url.strip() else None
    rerank = http_reranker(rerank_url) if rerank_url.strip() else None
    idx = TesourariaIndex(db_path, embed, rerank, read_only=True)
    hits_ok = 0
    mrr_sum = 0.0
    try:
        for i, q in enumerate(PILOT_QUESTIONS, 1):
            results = idx.search(q.query, k=k)
            rank = 0
            for pos, hit in enumerate(results, 1):
                haystack = f"{hit['heading']}\n{hit['text']}".casefold()
                doc_ok = hit["doc_code"].casefold() == q.expected_doc.casefold()
                terms_ok = all(t.casefold() in haystack for t in q.expected_terms)
                if doc_ok and terms_ok:
                    rank = pos
                    break
            if rank:
                hits_ok += 1
                mrr_sum += 1.0 / rank
            top_cit = (
                f"{results[0]['doc_code']} p.{results[0]['page_start']}" if results else "vazio"
            )
            status = f"OK @{rank}" if rank else f"MISS (top1={top_cit})"
            sys.stdout.write(f"[{i:02d}] {status:18s} | {q.query}\n")
    finally:
        idx.close()

    total = len(PILOT_QUESTIONS)
    sys.stdout.write(
        f"\nResumo: Recall@{k} = {hits_ok}/{total} ({100.0 * hits_ok / total:.1f}%) | "
        f"MRR = {mrr_sum / total:.3f}\n"
    )
    return 0


def main(argv: list[str] | None = None) -> int:
    """CLI de avaliação do piloto."""
    parser = argparse.ArgumentParser(
        description="Avaliação das 16 perguntas do piloto da Tesouraria"
    )
    parser.add_argument("--db", default=r"C:\dev\tesouraria-kb\tesouraria.sqlite3")
    parser.add_argument("--embed-url", default=os.environ.get("RAG_EMBED_URL", ""))
    parser.add_argument("--rerank-url", default=os.environ.get("RAG_RERANK_URL", ""))
    parser.add_argument("-k", type=int, default=5)
    args = parser.parse_args(argv)
    return evaluate(Path(args.db), args.embed_url, args.rerank_url, args.k)


if __name__ == "__main__":
    raise SystemExit(main())
