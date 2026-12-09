"""Testes das ferramentas de planilha (leitura de .xlsx), com pasta temporária."""

import tempfile
import unittest
from pathlib import Path

from openpyxl import Workbook

from central_ia.mcp_http_server import _optional_modules
from central_ia.planilha_tools import PlanilhaTools
from central_ia.write_gate import is_write_tool


class PlanilhaToolsTests(unittest.TestCase):
    def setUp(self):
        self._folder = tempfile.TemporaryDirectory()
        self.addCleanup(self._folder.cleanup)
        root = Path(self._folder.name)
        self.base = root / "planilhas"
        (self.base / "2026").mkdir(parents=True)
        (self.base / ".oculta").mkdir()
        book = Workbook()
        sheet = book.active
        sheet.title = "Gastos"
        sheet.append(["item", "valor"])
        sheet.append(["pão", 12.5])
        sheet.append(["total", None])
        book.create_sheet("Notas").append(["lembrete"])
        book.save(self.base / "2026" / "contas.xlsx")
        book.save(self.base / ".oculta" / "segredo.xlsx")
        book.save(root / "fora.xlsx")
        (self.base / "texto.csv").write_text("a,b", encoding="utf-8")
        self.tools = PlanilhaTools(self.base)

    def test_list_shows_visible_xlsx_only(self):
        self.assertEqual(self.tools.list({}), "2026/contas.xlsx")

    def test_read_first_sheet_as_tsv_with_sheet_names(self):
        answer = self.tools.read({"caminho": "2026/contas.xlsx"})

        self.assertEqual(
            answer, "abas: Gastos, Notas\naba: Gastos\nitem\tvalor\npão\t12.5\ntotal\t"
        )

    def test_read_named_sheet(self):
        answer = self.tools.read({"caminho": "2026/contas.xlsx", "aba": "Notas"})

        self.assertTrue(answer.endswith("aba: Notas\nlembrete"))

    def test_read_unknown_sheet_is_refused(self):
        with self.assertRaises(ValueError):
            self.tools.read({"caminho": "2026/contas.xlsx", "aba": "Nada"})

    def test_read_truncates_rows_and_characters(self):
        book = Workbook()
        for number in range(200):
            book.active.append([f"linha{number}", "x" * 100])
        book.save(self.base / "grande.xlsx")

        answer = self.tools.read({"caminho": "grande.xlsx"})

        self.assertLessEqual(len(answer), 4000)
        self.assertNotIn("linha199", answer)

    def test_read_refuses_bad_paths(self):
        for bad in (
            "../fora.xlsx",
            ".oculta/segredo.xlsx",
            "texto.csv",
            "C:\\x.xlsx",
            "\\\\servidor\\s\\x.xlsx",
            "Inexistente.xlsx",
            7,
        ):
            with self.assertRaises(ValueError, msg=str(bad)):
                self.tools.read({"caminho": bad})

    def test_read_refuses_big_or_corrupt_files(self):
        (self.base / "ruim.xlsx").write_bytes(b"nao e zip")
        (self.base / "enorme.xlsx").write_bytes(b"0" * (5_000_001))

        for bad in ("ruim.xlsx", "enorme.xlsx"):
            with self.assertRaises(ValueError, msg=bad):
                self.tools.read({"caminho": bad})

    def test_tools_are_read_only_for_the_write_gate(self):
        self.assertFalse(any(is_write_tool(name) for name in self.tools.tools()))

    def test_descriptions_warn_about_untrusted_content(self):
        self.assertIn("não confiável", self.tools.tools()["planilha_ler"].description)

    def test_server_loads_tools_from_env(self):
        tools = _optional_modules({"PLANILHAS_DIR": str(self.base)})

        self.assertEqual(
            {name for name in tools if name.startswith("planilha_")},
            {"planilha_listar", "planilha_ler"},
        )

    def test_base_must_be_a_folder(self):
        with self.assertRaises(ValueError):
            PlanilhaTools(self.base / "texto.csv")
