"""Testes do pipeline de ingestão da Tesouraria: checkpoint por página, roteamento nativo/VLM e arquivamento."""

from __future__ import annotations

import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from scripts.ingerir_tesouraria import (
    archive_old_edition,
    build_vlm_extractor,
    extract_pdf_with_checkpoint,
    list_source_pdfs,
)


class IngerirTesourariaTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)

    def test_checkpoint_resumes_without_reprocessing_completed_pages(self) -> None:
        pdf = self.root / "2.2 EXECUÇÃO FINANCEIRA_ 4 Ed NOV 26.pdf"
        pdf.write_bytes(b"%PDF-1.4 fake-image-pdf")
        ckpt = self.root / "checkpoints"

        calls: list[int] = []
        fail_on_p3 = True

        def fake_native(_path: Path) -> list[tuple[int, str, bytes]]:
            return [(1, "", b"img1"), (2, "", b"img2"), (3, "", b"img3")]

        def fake_vlm(_png: bytes, page_num: int) -> str:
            calls.append(page_num)
            if page_num == 3 and fail_on_p3:
                raise RuntimeError("interrupcao simulada")
            return f"## Página {page_num}\n\nTexto da página {page_num}."

        with self.assertRaises(RuntimeError):
            extract_pdf_with_checkpoint(pdf, ckpt, native_extract=fake_native, vlm_extract=fake_vlm)
        self.assertEqual(calls, [1, 2, 3])

        fail_on_p3 = False
        calls.clear()
        md, total_pages = extract_pdf_with_checkpoint(
            pdf, ckpt, native_extract=fake_native, vlm_extract=fake_vlm
        )
        self.assertEqual(calls, [3])
        self.assertEqual(total_pages, 3)
        self.assertIn("<!-- page: 1 -->", md)
        self.assertIn("<!-- page: 2 -->", md)
        self.assertIn("<!-- page: 3 -->", md)

    def test_native_text_pdf_skips_vlm(self) -> None:
        pdf = self.root / "Retenção_de_Tributos_na_Fonte.pdf"
        pdf.write_bytes(b"%PDF-1.4 fake-native")
        ckpt = self.root / "checkpoints"
        vlm_called = False

        def fake_native(_path: Path) -> list[tuple[int, str, bytes]]:
            return [(1, "Texto nativo longo " * 20, b""), (2, "Tabela tributária " * 20, b"")]

        def fake_vlm(_png: bytes, _page_num: int) -> str:
            nonlocal vlm_called
            vlm_called = True
            return ""

        md, total_pages = extract_pdf_with_checkpoint(
            pdf, ckpt, native_extract=fake_native, vlm_extract=fake_vlm
        )
        self.assertFalse(vlm_called)
        self.assertEqual(total_pages, 2)
        self.assertIn("<!-- page: 1 -->", md)
        self.assertIn("Tabela tributária", md)

    def test_mixed_pdf_uses_native_for_text_pages_and_vlm_for_image_pages(self) -> None:
        pdf = self.root / "misto.pdf"
        pdf.write_bytes(b"%PDF-1.4 fake-mixed")
        ckpt = self.root / "checkpoints"
        vlm_pages: list[int] = []

        def fake_native(_path: Path) -> list[tuple[int, str, bytes]]:
            return [
                (1, "Texto nativo abundante na página 1. " * 15, b""),
                (2, "", b"img-scan-p2"),
            ]

        def fake_vlm(_png: bytes, page_num: int) -> str:
            vlm_pages.append(page_num)
            return "Assinatura e anexo escaneado na p.2."

        md, total_pages = extract_pdf_with_checkpoint(
            pdf, ckpt, native_extract=fake_native, vlm_extract=fake_vlm
        )
        self.assertEqual(total_pages, 2)
        self.assertEqual(vlm_pages, [2])
        self.assertIn("Texto nativo abundante", md)
        self.assertIn("anexo escaneado na p.2", md)

    def test_archive_old_edition_moves_superseded_pdf(self) -> None:
        kb = self.root / "kb"
        pdfs_dir = kb / "pdfs"
        pdfs_dir.mkdir(parents=True)
        old_pdf = pdfs_dir / "2.2 EXECUÇÃO FINANCEIRA_ 3 Ed OUT 25.pdf"
        old_pdf.write_bytes(b"old")
        unrelated = pdfs_dir / "4.3 ENCERRAMENTO_ 6 Ed OUT 26.pdf"
        unrelated.write_bytes(b"keep")

        moved = archive_old_edition(kb, "2.2", "2.2 EXECUÇÃO FINANCEIRA_ 4 Ed NOV 26.pdf")
        self.assertEqual(len(moved), 1)
        self.assertFalse(old_pdf.exists())
        self.assertTrue(moved[0].is_file())
        self.assertIn("arquivo", moved[0].parts)
        self.assertTrue(unrelated.exists())

    def test_duplicate_download_is_skipped(self) -> None:
        src = self.root / "downloads"
        src.mkdir()
        (src / "Dtz_Encer_Exc_Fin_2026_assinada.pdf").write_bytes(b"a")
        (src / "Dtz_Encer_Exc_Fin_2026_assinada (1).pdf").write_bytes(b"a")
        found = list_source_pdfs(src)
        self.assertEqual([p.name for p in found], ["Dtz_Encer_Exc_Fin_2026_assinada.pdf"])

    def test_vlm_extractor_retries_on_timeout_with_repeat_penalty(self) -> None:
        payloads: list[dict[str, object]] = []
        timeouts: list[int] = []

        class _FakeResp:
            def __enter__(self) -> io.BytesIO:
                return io.BytesIO(
                    json.dumps({"choices": [{"message": {"content": "# Sumário"}}]}).encode()
                )

            def __exit__(self, *_args: object) -> None:
                return None

        def fake_urlopen(req: object, timeout: int = 0) -> _FakeResp:
            data = getattr(req, "data", b"{}")
            payloads.append(json.loads(data.decode("utf-8")))
            timeouts.append(timeout)
            if len(payloads) == 1:
                raise TimeoutError("timed out")
            return _FakeResp()

        ext = build_vlm_extractor(
            "http://127.0.0.1:8080/v1", timeout=300, max_retries=3, retry_delay=0.0
        )
        with mock.patch("urllib.request.urlopen", side_effect=fake_urlopen):
            out = ext(b"fake-png", 4)

        self.assertEqual(out, "# Sumário")
        self.assertEqual(timeouts, [300, 300])
        self.assertNotIn("repeat_penalty", payloads[0])
        self.assertEqual(payloads[1].get("repeat_penalty"), 1.1)

    def test_vlm_extractor_raises_after_exhausting_retries(self) -> None:
        calls = 0

        def always_timeout(_req: object, timeout: int = 0) -> object:
            nonlocal calls
            calls += 1
            raise TimeoutError("timed out")

        ext = build_vlm_extractor("http://127.0.0.1:8080/v1", max_retries=2, retry_delay=0.0)
        with (
            mock.patch("urllib.request.urlopen", side_effect=always_timeout),
            self.assertRaises(TimeoutError),
        ):
            ext(b"fake-png", 4)
        self.assertEqual(calls, 2)


if __name__ == "__main__":
    unittest.main()
