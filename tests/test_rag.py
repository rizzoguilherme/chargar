"""RAG local: pedaços, filtros de pasta e busca híbrida com embedder falso."""

import json
import tempfile
import threading
import unittest
import zlib
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from central_ia.rag import (
    PY_HEADING,
    QUERY_PREFIX,
    RagIndex,
    chunk_markdown,
    http_embedder,
    http_reranker,
    iter_notes,
)


def fake_embed(texts, is_query=False):
    out = []
    for text in texts:
        vec = [0.0] * 64
        for word in text.lower().split():
            vec[zlib.crc32(word.encode()) % 64] += 1.0
        out.append(vec)
    return out


class RagTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)

    def test_chunks_follow_headings_and_limit(self):
        text = "# A\n\n" + "x" * 100 + "\n\n" + "y" * 100 + "\n\n# B\n\ncorpo"
        chunks = chunk_markdown(text, max_chars=150)
        self.assertEqual([t for t, _ in chunks], ["A", "A", "B"])

    def test_long_code_without_blank_lines_is_split(self):
        code = "def f():\n" + "\n".join(f"    x{i} = {i}" for i in range(400))
        chunks = chunk_markdown(code, max_chars=200, heading=PY_HEADING)
        self.assertGreater(len(chunks), 5)
        self.assertTrue(all(len(c) <= 210 for _, c in chunks))

    def test_table_rows_become_chunks_with_header(self):
        text = "# T\n\n| Modelo | tok/s |\n|---|---|\n| a | 10 |\n| b | 20 |"
        chunks = chunk_markdown(text)
        self.assertEqual(len(chunks), 2)
        self.assertIn("| Modelo | tok/s |", chunks[1][1])
        self.assertIn("| b | 20 |", chunks[1][1])

    def test_hidden_and_excluded_folders_are_skipped(self):
        for rel in ("a.md", ".obsidian/b.md", "copilot/c.md", "ok/d.md"):
            path = self.root / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("# t\n\ntexto", encoding="utf-8")
        found = {p.name for p in iter_notes(self.root, exclude=("copilot",))}
        self.assertEqual(found, {"a.md", "d.md"})

    def test_hybrid_search_finds_literal_and_semantic(self):
        (self.root / "redes.md").write_text(
            "# Redes\n\nmodelo OSI tem sete camadas", encoding="utf-8"
        )
        (self.root / "bd.md").write_text(
            "# Banco\n\ncodigo ZX42 identifica a tabela", encoding="utf-8"
        )
        index = RagIndex(self.root / "i.sqlite3", fake_embed)
        self.addCleanup(index.close)
        self.assertEqual(index.index(self.root), 2)
        self.assertEqual(index.search("ZX42", k=1)[0]["path"], "bd.md")
        self.assertEqual(index.search("camadas OSI", k=1)[0]["path"], "redes.md")

    def _two_cats(self):
        (self.root / "a.md").write_text("# A\n\ngato preto", encoding="utf-8")
        (self.root / "b.md").write_text("# B\n\ngato branco gato", encoding="utf-8")

    def test_search_uses_reranker_order(self):
        self._two_cats()
        index = RagIndex(
            self.root / "i.sqlite3",
            fake_embed,
            rerank=lambda q, texts: [1.0 if "preto" in t else 0.0 for t in texts],
        )
        self.addCleanup(index.close)
        index.index(self.root)
        self.assertEqual(index.search("gato", k=2)[0]["path"], "a.md")

    def test_search_falls_back_to_hybrid_order_when_reranker_fails(self):
        self._two_cats()

        def broken(query, texts):
            raise OSError("fora do ar")

        index = RagIndex(self.root / "i.sqlite3", fake_embed, rerank=broken)
        self.addCleanup(index.close)
        index.index(self.root)
        self.assertEqual(len(index.search("gato", k=2)), 2)

    def test_reindex_if_changed_skips_when_unchanged(self):
        self._two_cats()
        calls = []

        def counting(texts, is_query=False):
            calls.append(len(texts))
            return fake_embed(texts, is_query)

        index = RagIndex(self.root / "i.sqlite3", counting)
        self.addCleanup(index.close)
        self.assertEqual(index.reindex_if_changed(self.root), 2)
        before = len(calls)
        self.assertIsNone(index.reindex_if_changed(self.root))
        self.assertEqual(len(calls), before)

    def test_reindex_if_changed_after_edit_and_delete(self):
        self._two_cats()
        index = RagIndex(self.root / "i.sqlite3", fake_embed)
        self.addCleanup(index.close)
        index.reindex_if_changed(self.root)
        (self.root / "a.md").write_text("# A\n\ncachorro marrom", encoding="utf-8")
        self.assertEqual(index.reindex_if_changed(self.root), 2)
        self.assertEqual(index.search("cachorro", k=1)[0]["path"], "a.md")
        (self.root / "a.md").unlink()
        self.assertEqual(index.reindex_if_changed(self.root), 1)
        self.assertEqual({h["path"] for h in index.search("cachorro gato", k=5)}, {"b.md"})

    def test_failed_embedding_keeps_the_previous_index(self):
        self._two_cats()
        index = RagIndex(self.root / "i.sqlite3", fake_embed)
        self.addCleanup(index.close)
        index.index(self.root)

        def down(texts, is_query=False):
            raise RuntimeError("servidor de embedding indisponível")

        index.embed = down
        (self.root / "c.md").write_text("# C\n\nnovo", encoding="utf-8")
        with self.assertRaises(RuntimeError):
            index.reindex_if_changed(self.root)
        index.embed = fake_embed
        self.assertEqual(index.search("gato", k=5)[0]["path"] in {"a.md", "b.md"}, True)

    def test_http_embedder_reports_unreachable_server(self):
        with self.assertRaisesRegex(RuntimeError, "indisponível"):
            http_embedder("http://127.0.0.1:1/v1")(["x"])

    def test_http_reranker_parses_scores(self):
        body = {
            "results": [{"index": 1, "relevance_score": 0.9}, {"index": 0, "relevance_score": 0.1}]
        }

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                self.rfile.read(int(self.headers["Content-Length"]))
                raw = json.dumps(body).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def log_message(self, *args):
                pass

        server = HTTPServer(("127.0.0.1", 0), Handler)
        self.addCleanup(server.server_close)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        url = f"http://127.0.0.1:{server.server_address[1]}/v1"
        self.assertEqual(http_reranker(url)("q", ["a", "b"]), [0.1, 0.9])

    def test_cli_refresh_refuses_missing_or_empty_folder_and_keeps_index(self):
        from unittest import mock

        from central_ia.rag import main

        self._two_cats()
        db = self.root / "i.sqlite3"
        index = RagIndex(db, fake_embed)
        index.index(self.root)
        index.close()
        (self.root / "vazia").mkdir()
        with mock.patch.dict("os.environ", {"RAG_DB": str(db)}):
            self.assertEqual(main(["refresh", str(self.root / "nao-existe")]), 1)
            self.assertEqual(main(["refresh", str(self.root / "vazia")]), 1)
        again = RagIndex(db, fake_embed)
        self.addCleanup(again.close)
        self.assertEqual(len(again.search("gato", k=5)), 2)

    def test_cli_refresh_empties_index_when_synced_vault_is_really_empty(self):
        from unittest import mock

        from central_ia.rag import main

        self._two_cats()
        db = self.root / "i.sqlite3"
        index = RagIndex(db, fake_embed)
        index.index(self.root)
        index.close()
        synced = self.root / "sincronizado"
        synced.mkdir()
        (synced / ".sync-ok").write_text("", encoding="utf-8")
        with mock.patch.dict("os.environ", {"RAG_DB": str(db)}):
            self.assertEqual(main(["refresh", str(synced)]), 0)
        again = RagIndex(db, fake_embed)
        self.addCleanup(again.close)
        self.assertEqual(again.search("gato", k=5), [])

    def test_http_embedder_query_prefix_is_configurable_and_off_by_default(self):
        seen = []

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                seen.append(payload["input"][0])
                raw = json.dumps({"data": [{"index": 0, "embedding": [1.0, 0.0]}]}).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def log_message(self, *args):
                pass

        server = HTTPServer(("127.0.0.1", 0), Handler)
        self.addCleanup(server.server_close)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        url = f"http://127.0.0.1:{server.server_address[1]}/v1"

        http_embedder(url)(["pergunta"], True)
        http_embedder(url, query_prefix=QUERY_PREFIX)(["pergunta"], True)

        self.assertEqual(seen[0], "pergunta")
        self.assertEqual(seen[1], QUERY_PREFIX + "pergunta")


if __name__ == "__main__":
    unittest.main()
