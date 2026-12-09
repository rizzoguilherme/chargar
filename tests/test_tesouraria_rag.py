"""Testes do motor RAG da Tesouraria: parser, versionamento, índice híbrido e referências cruzadas."""

from __future__ import annotations

import tempfile
import unittest
import zlib
from pathlib import Path

from central_ia.tesouraria_rag import (
    DocMeta,
    TesourariaIndex,
    extract_crossrefs,
    is_duplicate_download,
    parse_paginated_markdown,
    parse_pdf_filename,
)


def _fake_embed(texts: list[str], is_query: bool = False) -> list[list[float]]:
    del is_query
    out: list[list[float]] = []
    for text in texts:
        vec = [0.0] * 64
        for word in text.lower().split():
            vec[zlib.crc32(word.encode()) % 64] += 1.0
        out.append(vec)
    return out


class TesourariaParserTests(unittest.TestCase):
    def test_parse_pdf_filename_standard_cartilha(self) -> None:
        meta = parse_pdf_filename("2.2 EXECUÇÃO FINANCEIRA_ 4 Ed NOV 26.pdf - SEF Drive.pdf")
        self.assertEqual(meta.doc_code, "2.2")
        self.assertEqual(meta.edition, "4 Ed NOV 26")
        self.assertIn("EXECUÇÃO FINANCEIRA", meta.title)
        self.assertEqual(
            meta.source_file, "2.2 EXECUÇÃO FINANCEIRA_ 4 Ed NOV 26.pdf - SEF Drive.pdf"
        )

    def test_parse_pdf_filename_dcont_and_native(self) -> None:
        dcont = parse_pdf_filename(
            "DCont 1 GESTÃO DOS RECURSOS FINANCEIROS_ 7 Ed_ SET 26.pdf - SEF Drive.pdf"
        )
        self.assertEqual(dcont.doc_code, "DCont-1")
        self.assertEqual(dcont.edition, "7 Ed SET 26")
        self.assertIn("GESTÃO DOS RECURSOS FINANCEIROS", dcont.title)

        native = parse_pdf_filename("Retenção_de_Tributos_na_Fonte.pdf")
        self.assertEqual(native.doc_code, "Retencao-de-Tributos-na-Fonte")
        self.assertEqual(native.edition, "")
        self.assertIn("Retenção", native.title)

    def test_parse_pdf_filename_override(self) -> None:
        overrides = {
            "diretrizdocmt.pdf": {
                "doc_code": "Dtz-Cmt",
                "title": "Diretriz do Comandante",
                "edition": "2026",
            }
        }
        meta = parse_pdf_filename("diretrizdocmt.pdf", overrides=overrides)
        self.assertEqual(meta.doc_code, "Dtz-Cmt")
        self.assertEqual(meta.title, "Diretriz do Comandante")
        self.assertEqual(meta.edition, "2026")

    def test_is_duplicate_download(self) -> None:
        self.assertTrue(is_duplicate_download("Dtz_Encer_Exc_Fin_2026_assinada (1).pdf"))
        self.assertTrue(is_duplicate_download("manual (2).pdf"))
        self.assertFalse(is_duplicate_download("Dtz_Encer_Exc_Fin_2026_assinada.pdf"))
        self.assertFalse(is_duplicate_download("12.2 GCALC (GCALC)_ 5Ed OUT26.pdf"))

    def test_parse_paginated_markdown_preserves_page_ranges_and_tables(self) -> None:
        md = (
            "<!-- page: 1 -->\n"
            "# 1. FINALIDADE\n\n"
            "Controle preventivo das despesas.\n\n"
            "<!-- page: 2 -->\n"
            "Continuação da finalidade na página 2.\n\n"
            "## 1.1 Alíquotas\n\n"
            "| Natureza | Alíquota | Código |\n"
            "| --- | --- | --- |\n"
            "| Serviços | 4,8% | 6190 |\n"
            "| Bens | 1,2% | 6147 |\n"
        )
        sections = parse_paginated_markdown(md)
        self.assertEqual(len(sections), 2)
        self.assertEqual(sections[0].heading, "1. FINALIDADE")
        self.assertEqual(sections[0].page_start, 1)
        self.assertEqual(sections[0].page_end, 2)
        self.assertIn("Continuação da finalidade", sections[0].text)

        self.assertEqual(sections[1].heading, "1.1 Alíquotas")
        self.assertEqual(sections[1].section_path, "1. FINALIDADE > 1.1 Alíquotas")
        self.assertEqual(sections[1].page_start, 2)
        self.assertEqual(sections[1].page_end, 2)
        self.assertIn("| Serviços | 4,8% | 6190 |", sections[1].text)

    def test_extract_crossrefs_finds_macrofuncao_contas_and_cartilhas(self) -> None:
        md = (
            "<!-- page: 8 -->\n"
            "## Encerramento\n\n"
            "Observar o Item 5.3.3 da Macrofunção 02.03.18 e zerar a conta 11311.02.00.\n"
            "Consultar também o Caderno 8.1 e a orientação DCont 1.\n"
        )
        sections = parse_paginated_markdown(md)
        refs = extract_crossrefs("4.3", sections)
        targets = {(r.target_ref, r.target_doc) for r in refs}
        self.assertIn(("Macrofunção 02.03.18", None), targets)
        self.assertIn(("11311.02.00", None), targets)
        self.assertIn(("8.1", "8.1"), targets)
        self.assertIn(("DCont-1", "DCont-1"), targets)

    def test_parse_paginated_markdown_without_headings_splits_by_page(self) -> None:
        md = (
            "<!-- page: 1 -->\nTexto da página 1.\n\n"
            "<!-- page: 2 -->\nTexto da página 2.\n\n"
            "<!-- page: 3 -->\nTexto exclusivo da página 3.\n"
        )
        sections = parse_paginated_markdown(md)
        self.assertEqual(
            [(s.heading, s.page_start, s.page_end) for s in sections],
            [("Página 1", 1, 1), ("Página 2", 2, 2), ("Página 3", 3, 3)],
        )

    def test_page_marker_before_heading_does_not_extend_previous_section(self) -> None:
        md = (
            "<!-- page: 1 -->\n# Seção A\n\nConteúdo só na p.1.\n\n"
            "<!-- page: 2 -->\n# Seção B\n\nConteúdo só na p.2.\n"
        )
        sections = parse_paginated_markdown(md)
        self.assertEqual(
            [(s.heading, s.page_start, s.page_end) for s in sections],
            [("Seção A", 1, 1), ("Seção B", 2, 2)],
        )


class TesourariaIndexTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.db_path = Path(self._tmp.name) / "tesouraria.sqlite3"

    def test_upsert_and_incremental_skip(self) -> None:
        calls = 0

        def counting_embed(texts: list[str], is_query: bool = False) -> list[list[float]]:
            nonlocal calls
            calls += 1
            return _fake_embed(texts, is_query)

        meta = DocMeta("4.3", "Encerramento do Exercício", "6 Ed OUT 26", "4.3.pdf")
        md = "<!-- page: 8 -->\n## Encerramento\n\nNão emitir GRU na última semana de dezembro.\n"
        idx = TesourariaIndex(self.db_path, counting_embed)
        self.addCleanup(idx.close)

        first = idx.upsert_document(meta, md, pages=19)
        self.assertGreater(first, 0)
        self.assertEqual(calls, 1)

        second = idx.upsert_document(meta, md, pages=19)
        self.assertEqual(second, 0)
        self.assertEqual(calls, 1)

    def test_upsert_replaces_old_edition_without_orphans(self) -> None:
        idx = TesourariaIndex(self.db_path, _fake_embed)
        self.addCleanup(idx.close)

        old_meta = DocMeta("2.2", "Execução Financeira", "3 Ed OUT 25", "2.2_v3.pdf")
        old_md = "<!-- page: 1 -->\n## Antigo\n\nRegra revogada da conta 99999.00.00.\n"
        idx.upsert_document(old_meta, old_md, pages=10)

        new_meta = DocMeta("2.2", "Execução Financeira", "4 Ed NOV 26", "2.2_v4.pdf")
        new_md = "<!-- page: 1 -->\n## Vigente\n\nRegra vigente da conta 11311.02.00.\n"
        idx.upsert_document(new_meta, new_md, pages=59)

        docs = idx.list_documents()
        self.assertEqual(len(docs), 1)
        self.assertEqual(docs[0]["edition"], "4 Ed NOV 26")
        self.assertEqual(idx.search("revogada 99999.00.00"), [])
        self.assertEqual(idx.find_related("99999.00.00"), [])
        hits = idx.search("11311.02.00")
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0]["edition"], "4 Ed NOV 26")

    def test_search_handles_special_fts_chars_and_account_codes(self) -> None:
        idx = TesourariaIndex(self.db_path, _fake_embed)
        self.addCleanup(idx.close)

        meta = DocMeta("4.3", "Encerramento", "6 Ed OUT 26", "4.3.pdf")
        md = (
            "<!-- page: 8 -->\n## Contas\n\n"
            "Saldo na conta 11311.02.00 e Macrofunção 02.03.18. Usar >ATUUG no SIAFI.\n"
        )
        idx.upsert_document(meta, md, pages=19)

        for query in (
            "11311.02.00",
            ">ATUUG",
            "Macrofunção 02.03.18",
            'quota "especial" * (teste)',
        ):
            hits = idx.search(query)
            self.assertIsInstance(hits, list)
        self.assertGreaterEqual(len(idx.search("11311.02.00")), 1)

    def test_search_filters_by_doc_code(self) -> None:
        idx = TesourariaIndex(self.db_path, _fake_embed)
        self.addCleanup(idx.close)

        idx.upsert_document(
            DocMeta("2.2", "Execução", "4 Ed NOV 26", "2.2.pdf"),
            "<!-- page: 5 -->\n## Pagamento\n\nOrdem de pagamento no SIAFI.\n",
            pages=59,
        )
        idx.upsert_document(
            DocMeta("4.3", "Encerramento", "6 Ed OUT 26", "4.3.pdf"),
            "<!-- page: 8 -->\n## Encerramento\n\nOrdem de pagamento até 14 horas.\n",
            pages=19,
        )
        hits = idx.search("Ordem de pagamento", doc_code="4.3")
        self.assertTrue(hits)
        self.assertTrue(all(h["doc_code"] == "4.3" for h in hits))

    def test_read_section_or_page_returns_full_parent_text(self) -> None:
        idx = TesourariaIndex(self.db_path, _fake_embed)
        self.addCleanup(idx.close)

        long_table = "\n".join(f"| Serviço {i} | 4,8% | 6190 |" for i in range(30))
        md = (
            "<!-- page: 16 -->\n"
            "## Tabela Tributária\n\n"
            "| Natureza | Alíquota | Código |\n| --- | --- | --- |\n"
            f"{long_table}\n"
        )
        idx.upsert_document(DocMeta("Retencao", "Retenção", "", "ret.pdf"), md, pages=70)

        by_page = idx.read_section_or_page("Retencao", page=16)
        self.assertEqual(len(by_page), 1)
        self.assertGreater(len(by_page[0]["text"]), 600)
        self.assertIn("Serviço 29", by_page[0]["text"])

        by_sec = idx.read_section_or_page("Retencao", section="Tabela Tributária")
        self.assertEqual(len(by_sec), 1)
        self.assertIn("Serviço 0", by_sec[0]["text"])

    def test_find_related_and_export_catalogo(self) -> None:
        idx = TesourariaIndex(self.db_path, _fake_embed)
        self.addCleanup(idx.close)

        idx.upsert_document(
            DocMeta("4.3", "Encerramento", "6 Ed OUT 26", "4.3.pdf"),
            "<!-- page: 8 -->\n## Regras\n\nVer Macrofunção 02.03.18 e Caderno 8.1.\n",
            pages=19,
        )
        related = idx.find_related("02.03.18")
        self.assertEqual(len(related), 1)
        self.assertEqual(related[0]["src_doc"], "4.3")

        catalogo = idx.export_catalogo()
        self.assertEqual(len(catalogo["documents"]), 1)
        self.assertEqual(catalogo["documents"][0]["doc_code"], "4.3")
        self.assertGreaterEqual(len(catalogo["crossrefs"]), 2)
        self.assertEqual(idx.find_related("%"), [])

    def test_readonly_open_handles_hash_in_path(self) -> None:
        special_db = Path(self._tmp.name) / "tesouraria #1.sqlite3"
        writer = TesourariaIndex(special_db, _fake_embed)
        writer.upsert_document(
            DocMeta("4.3", "Encerramento", "6 Ed OUT 26", "4.3.pdf"),
            "<!-- page: 1 -->\nTexto p1.\n\n<!-- page: 2 -->\nTexto p2.\n\n<!-- page: 3 -->\nSó p3.\n",
            pages=3,
        )
        writer.close()

        reader = TesourariaIndex(special_db, _fake_embed, read_only=True)
        self.addCleanup(reader.close)
        p3 = reader.read_section_or_page("4.3", page=3)
        self.assertEqual(len(p3), 1)
        self.assertEqual(p3[0]["text"], "Só p3.")


if __name__ == "__main__":
    unittest.main()


class ChunkEmptyTableRowTests(unittest.TestCase):
    def test_chunk_section_skips_empty_table_rows(self) -> None:
        from central_ia.tesouraria_rag import SectionRecord, _chunk_section

        text = "| A | B |\n|---|---|\n| x | y |\n" + "| | |\n" * 50
        sec = SectionRecord(section_path="1", heading="H", page_start=1, page_end=1, text=text)
        chunks = _chunk_section(sec)
        self.assertEqual(len(chunks), 1)
        self.assertIn("| x | y |", chunks[0])

    def test_safe_fts_query_filters_stopwords_and_expands_accounts(self) -> None:
        from central_ia.tesouraria_rag import _safe_fts_query

        q1 = _safe_fts_query("como fazer um pagamento com SCDP")
        self.assertIn('"scdp"', q1)
        self.assertIn('"pagamento"', q1)
        self.assertNotIn('"como"', q1)
        self.assertNotIn('"fazer"', q1)

        q2 = _safe_fts_query("E a 113110200?")
        self.assertIn('"113110200"', q2)
        self.assertIn('"11311.02.00"', q2)

        q3 = _safe_fts_query("conta 11311.02.00")
        self.assertIn('"11311.02.00"', q3)
        self.assertIn('"113110200"', q3)
        self.assertNotIn('"conta"', q3)

    def test_search_deduplicates_chunks_from_same_section(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        idx = TesourariaIndex(Path(tmp.name) / "dedup.sqlite3")
        self.addCleanup(idx.close)
        long_sec = "\n\n".join(
            f"Parágrafo {i} sobre SCDP diárias e passagens." * 15 for i in range(6)
        )
        md = (
            f"<!-- page: 1 -->\n## Seção Longa SCDP\n\n{long_sec}\n\n"
            "<!-- page: 2 -->\n## Documentos no SIAFI\n\nDocumento hábil AV gerado pelo SCDP.\n"
        )
        idx.upsert_document(DocMeta("7.1", "SCDP", "", "7.1.pdf"), md, pages=2)
        hits = idx.search("SCDP", k=5)
        self.assertEqual(len(hits), 2)
        self.assertEqual({h["heading"] for h in hits}, {"Seção Longa SCDP", "Documentos no SIAFI"})
