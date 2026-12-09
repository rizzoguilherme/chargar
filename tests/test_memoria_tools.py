"""Testes de `memoria_buscar`: índice temporário, embedder falso e marcador de sincronização."""

import os
import tempfile
import time
import unittest
import zlib
from pathlib import Path

from central_ia.memoria_tools import MemoriaTools
from central_ia.rag import RagIndex


def fake_embed(texts, is_query=False):
    out = []
    for text in texts:
        vec = [0.0] * 64
        for word in text.lower().split():
            vec[zlib.crc32(word.encode()) % 64] += 1.0
        out.append(vec)
    return out


def down(texts, is_query=False):
    raise RuntimeError("servidor de embedding indisponível")


class MemoriaToolsTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.vault = self.root / "cofre"
        self.vault.mkdir()
        (self.vault / "redes.md").write_text(
            "# Redes\n\nmodelo OSI tem sete camadas", encoding="utf-8"
        )
        self.db = self.root / "i.sqlite3"
        index = RagIndex(self.db, fake_embed)
        index.index(self.vault)
        index.close()
        self.marker = self.root / ".sync-ok"
        self.marker.write_text("", encoding="utf-8")

    def _tools(self, embed=fake_embed, marker=True):
        return MemoriaTools(self.db, embed, None, self.marker if marker else None)

    def test_buscar_returns_path_title_snippet_and_sync_date(self):
        answer = self._tools().search({"consulta": "camadas OSI"})

        self.assertIn("redes.md # Redes", answer)
        self.assertIn("sete camadas", answer)
        self.assertIn("Cofre sincronizado em", answer)
        self.assertNotIn("AVISO", answer)

    def test_buscar_warns_when_sync_older_than_24h(self):
        old = time.time() - 25 * 3600
        os.utime(self.marker, (old, old))

        self.assertIn("índice desatualizado desde", self._tools().search({"consulta": "OSI"}))

    def test_buscar_warns_when_sync_is_unknown(self):
        self.assertIn("AVISO", self._tools(marker=False).search({"consulta": "OSI"}))

    def test_buscar_empty_or_missing_index_message(self):
        missing = MemoriaTools(self.root / "nao-existe.sqlite3", fake_embed)
        self.assertIn("índice vazio", missing.search({"consulta": "x"}))
        self.assertFalse((self.root / "nao-existe.sqlite3").exists())
        empty_db = self.root / "vazio.sqlite3"
        RagIndex(empty_db, fake_embed).close()
        self.assertIn("índice vazio", MemoriaTools(empty_db, fake_embed).search({"consulta": "x"}))

    def test_buscar_embedder_down_message_without_traceback(self):
        answer = self._tools(embed=down).search({"consulta": "OSI"})

        self.assertIn("embedding está fora do ar", answer)
        self.assertNotIn("Traceback", answer)

    def test_n_is_capped_at_10(self):
        for i in range(15):
            (self.vault / f"n{i}.md").write_text(f"# N{i}\n\ncamadas {i}", encoding="utf-8")
        index = RagIndex(self.db, fake_embed)
        index.index(self.vault)
        index.close()

        answer = self._tools().search({"consulta": "camadas", "n": 50})

        self.assertEqual(answer.count(".md"), 10)

    def test_consulta_and_n_must_be_valid(self):
        for bad in (
            {"consulta": 7},
            {"consulta": "  "},
            {"consulta": "x", "n": "5"},
            {"consulta": "x", "n": True},
        ):
            with self.assertRaises(ValueError, msg=str(bad)):
                self._tools().search(bad)

    def test_optional_module_registered_with_memoria_db(self):
        from central_ia.mcp_http_server import _optional_modules

        tools = _optional_modules({"MEMORIA_DB": str(self.db)})

        self.assertIn("memoria_buscar", tools)


if __name__ == "__main__":
    unittest.main()
