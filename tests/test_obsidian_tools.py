"""Testes das ferramentas do Obsidian (leitura e criação), com cofre temporário."""

import os
import tempfile
import unittest
from pathlib import Path

from central_ia.obsidian_tools import ObsidianTools

import pytest
from datetime import date


def test_apagar_nota_move_para_lixeira_datada(tmp_path):
    """A nota mantém seu caminho relativo e conteúdo na lixeira."""
    source = tmp_path / "pasta/nota.md"
    source.parent.mkdir()
    source.write_bytes(b"conteudo")
    tools = ObsidianTools(tmp_path)
    assert "lixeira" in tools.delete_note({"caminho": "pasta/nota.md"})
    assert not source.exists()
    assert (
        tmp_path / "_lixeira" / date.today().isoformat() / "pasta/nota.md"
    ).read_bytes() == b"conteudo"
    assert "obsidian_apagar_nota" in tools.tools()


@pytest.mark.parametrize(
    "name",
    ["../fora.md", "/fora.md", "C:/fora.md", "nota.txt", "_lixeira/nota.md", "_LIXEIRA/nota.md"],
)
def test_apagar_nota_recusa_caminhos_invalidos(tmp_path, name):
    """Entradas inválidas não movimentam nenhum arquivo."""
    with pytest.raises(ValueError):
        ObsidianTools(tmp_path).delete_note({"caminho": name})


def test_apagar_nota_recusa_symlink(tmp_path):
    """Até um link para dentro do cofre é recusado."""
    source = tmp_path / "nota.md"
    source.write_text("original")
    link = tmp_path / "link.md"
    try:
        link.symlink_to(source)
    except OSError:
        pytest.skip("symlink indisponível neste Windows")
    with pytest.raises(ValueError):
        ObsidianTools(tmp_path).delete_note({"caminho": "link.md"})
    assert source.read_text() == "original"


def test_apagar_nota_nome_repetido_nao_sobrescreve(tmp_path):
    """Duas exclusões da mesma nota preservam ambas as versões."""
    source = tmp_path / "nota.md"
    tools = ObsidianTools(tmp_path)
    for content in ("primeiro", "segundo"):
        source.write_text(content)
        tools.delete_note({"caminho": "nota.md"})
    folder = tmp_path / "_lixeira" / date.today().isoformat()
    assert sorted(p.read_text() for p in folder.iterdir()) == ["primeiro", "segundo"]


@pytest.mark.parametrize("linked", ["nota.md", "_lixeira"])
def test_apagar_nota_recusa_reparse_point(tmp_path, monkeypatch, linked):
    """Links na origem e na lixeira são recusados mesmo sem privilégio de symlink."""
    source = tmp_path / "nota.md"
    source.write_text("preservado")
    monkeypatch.setattr(
        "central_ia.obsidian_tools._is_link_or_junction", lambda path: path.name == linked
    )
    with pytest.raises(ValueError):
        ObsidianTools(tmp_path).delete_note({"caminho": "nota.md"})
    assert source.read_text() == "preservado"


class ObsidianToolsTests(unittest.TestCase):
    def setUp(self):
        self._folder = tempfile.TemporaryDirectory()
        self.addCleanup(self._folder.cleanup)
        root = Path(self._folder.name)
        self.vault = root / "cofre"
        for name, text in {
            "Compras.md": "pão e leite",
            "Projeto/Banco de dados.md": "modelagem conceitual",
            ".obsidian/config.md": "segredo de plugin",
            "copilot/conversa.md": "pão",
            "imagem.png": "pão",
        }.items():
            path = self.vault / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        (root / "fora.md").write_text("fora do cofre", encoding="utf-8")
        self.tools = ObsidianTools(self.vault)

    def test_search_matches_text_and_name_and_skips_hidden_and_non_notes(self):
        self.assertEqual(self.tools.search({"consulta": "pão"}), "Compras.md")
        self.assertEqual(self.tools.search({"consulta": "banco"}), "Projeto/Banco de dados.md")
        self.assertEqual(self.tools.search({"consulta": "segredo"}), "nenhuma nota encontrada")

    def test_search_requires_all_terms(self):
        self.assertEqual(
            self.tools.search({"consulta": "pão modelagem"}), "nenhuma nota encontrada"
        )

    def test_read_returns_text_and_truncates(self):
        (self.vault / "Longa.md").write_text("a" * 9000, encoding="utf-8")

        self.assertEqual(self.tools.read({"caminho": "Compras.md"}), "pão e leite")
        self.assertEqual(len(self.tools.read({"caminho": "Longa.md"})), 4000)

    def test_read_refuses_paths_outside_the_vault_or_hidden(self):
        for bad in (
            "../fora.md",
            "Projeto/../../fora.md",
            ".obsidian/config.md",
            "copilot/conversa.md",
            "Compras.txt",
            "Inexistente.md",
            7,
        ):
            with self.assertRaises(ValueError, msg=str(bad)):
                self.tools.read({"caminho": bad})

    def test_read_refuses_unc_absolute_and_drive_paths_without_touching_disk(self):
        for bad in ("\\\\servidor\\share\\x.md", "//servidor/share/x.md", "C:\\x.md", "/etc/x.md"):
            with self.assertRaises(ValueError, msg=bad):
                self.tools.read({"caminho": bad})

    def test_vault_must_be_a_folder(self):
        with self.assertRaises(ValueError):
            ObsidianTools(self.vault / "Compras.md")

    def test_create_writes_a_new_note_and_makes_folders(self):
        answer = self.tools.create({"caminho": "Ideias/nova.md", "texto": "olá"})

        self.assertEqual(answer, "nota criada: Ideias/nova.md")
        self.assertEqual((self.vault / "Ideias/nova.md").read_text(encoding="utf-8"), "olá")

    def test_create_never_overwrites(self):
        with self.assertRaises(ValueError):
            self.tools.create({"caminho": "Compras.md", "texto": "novo"})
        self.assertEqual((self.vault / "Compras.md").read_text(encoding="utf-8"), "pão e leite")

    def test_create_refuses_paths_outside_the_vault_hidden_folders_and_non_notes(self):
        names = (
            "../fora2.md",
            "/abs.md",
            "C:\\x.md",
            ".obsidian/x.md",
            "copilot/x.md",
            "a.txt",
            "Compras.md:fluxo.md",
            "x.txt:y.md",
            "CON.md",
            "nul.md",
            "a /b.md",
            "pasta./b.md",
        )
        for name in names:
            with self.assertRaises(ValueError, msg=name):
                self.tools.create({"caminho": name, "texto": "x"})
        self.assertFalse((self.vault.parent / "fora2.md").exists())

    def test_create_refuses_huge_text(self):
        with self.assertRaises(ValueError):
            self.tools.create({"caminho": "grande.md", "texto": "a" * 20_001})

    def test_obsidian_copia_para_anexos_e_linka(self):
        from unittest.mock import patch

        with tempfile.TemporaryDirectory() as folder:
            image_root = Path(folder) / "saida"
            image_root.mkdir()
            task_dir = image_root / "12345678-task"
            task_dir.mkdir()
            image = task_dir / "grafico.png"
            image.write_bytes(b"png")
            with patch("central_ia.image_paths.IMAGE_ROOT", image_root):
                result = self.tools.create(
                    {"caminho": "Ideias/imagem.md", "texto": "olá", "imagem": str(image)}
                )
        self.assertEqual(result, "nota criada: Ideias/imagem.md")
        self.assertEqual(
            (self.vault / "Ideias/imagem.md").read_text(encoding="utf-8"),
            "olá\n\n![[12345678-grafico.png]]",
        )
        self.assertEqual((self.vault / "Anexos/12345678-grafico.png").read_bytes(), b"png")

    def test_anexos_com_mesmo_nome_usam_prefixo_da_tarefa(self):
        from unittest.mock import patch

        with tempfile.TemporaryDirectory() as folder:
            image_root = Path(folder) / "saida"
            first_dir = image_root / "12345678-a"
            second_dir = image_root / "87654321-b"
            first_dir.mkdir(parents=True)
            second_dir.mkdir()
            first = first_dir / "grafico.png"
            second = second_dir / "grafico.png"
            first.write_bytes(b"primeira")
            second.write_bytes(b"segunda")
            with patch("central_ia.image_paths.IMAGE_ROOT", image_root):
                self.tools.create({"caminho": "Ideias/um.md", "texto": "1", "imagem": str(first)})
                self.tools.create(
                    {"caminho": "Ideias/dois.md", "texto": "2", "imagem": str(second)}
                )
        self.assertEqual((self.vault / "Anexos/12345678-grafico.png").read_bytes(), b"primeira")
        self.assertEqual((self.vault / "Anexos/87654321-grafico.png").read_bytes(), b"segunda")

    def test_obsidian_recusa_imagem_acima_do_limite(self):
        from unittest.mock import patch

        from central_ia.bridge_types import MAX_FILE_BYTES

        with tempfile.TemporaryDirectory() as folder:
            image_root = Path(folder) / "saida"
            task_dir = image_root / "12345678-a"
            task_dir.mkdir(parents=True)
            image = task_dir / "grande.png"
            image.write_bytes(b"x" * (MAX_FILE_BYTES + 1))
            with patch("central_ia.image_paths.IMAGE_ROOT", image_root):
                with self.assertRaises(ValueError):
                    self.tools.create(
                        {"caminho": "Ideias/grande.md", "texto": "x", "imagem": str(image)}
                    )
        self.assertFalse((self.vault / "Ideias/grande.md").exists())

    def test_obsidian_recusa_nome_de_anexo_que_quebra_o_link(self):
        from unittest.mock import patch

        with tempfile.TemporaryDirectory() as folder:
            image_root = Path(folder) / "saida"
            task_dir = image_root / "12345678-task"
            task_dir.mkdir(parents=True)
            image = task_dir / "bad]].png"
            image.write_bytes(b"png")
            with patch("central_ia.image_paths.IMAGE_ROOT", image_root):
                with self.assertRaises(ValueError):
                    self.tools.create(
                        {"caminho": "Ideias/invalida.md", "texto": "x", "imagem": str(image)}
                    )
        self.assertFalse((self.vault / "Ideias/invalida.md").exists())

    def test_obsidian_recusa_anexos_como_arquivo_ou_juncao_externa(self):
        from unittest.mock import patch

        with tempfile.TemporaryDirectory() as folder, tempfile.TemporaryDirectory() as outside:
            image_root = Path(folder) / "saida"
            task_dir = image_root / "12345678-task"
            task_dir.mkdir(parents=True)
            image = task_dir / "grafico.png"
            image.write_bytes(b"png")
            attachments = self.vault / "Anexos"
            attachments.write_text("arquivo", encoding="utf-8")
            with patch("central_ia.image_paths.IMAGE_ROOT", image_root):
                with self.assertRaises(ValueError):
                    self.tools.create(
                        {"caminho": "Ideias/a.md", "texto": "x", "imagem": str(image)}
                    )
            attachments.unlink()
            if os.name == "nt":
                import _winapi

                _winapi.CreateJunction(outside, str(attachments))
            else:
                attachments.symlink_to(outside, target_is_directory=True)
            try:
                with patch("central_ia.image_paths.IMAGE_ROOT", image_root):
                    with self.assertRaises(ValueError):
                        self.tools.create(
                            {"caminho": "Ideias/b.md", "texto": "x", "imagem": str(image)}
                        )
                self.assertEqual(list(Path(outside).iterdir()), [])
            finally:
                if attachments.is_symlink():
                    attachments.unlink()
                elif attachments.exists():
                    os.rmdir(attachments)

    def test_obsidian_recusa_imagens_invalidas_sem_criar_nota(self):
        from unittest.mock import patch

        with tempfile.TemporaryDirectory() as folder:
            image_root = Path(folder) / "saida"
            image_root.mkdir()
            outside = Path(folder) / "fora.png"
            outside.write_bytes(b"png")
            with patch("central_ia.image_paths.IMAGE_ROOT", image_root):
                for image in (
                    str(outside),
                    "var/ponte/saida/../x.png",
                    "var/ponte/saida_x/a.png",
                    str(image_root / "missing.png"),
                    str(image_root / "bad.txt"),
                ):
                    with self.subTest(image=image), self.assertRaises(ValueError):
                        self.tools.create(
                            {"caminho": "Ideias/invalida.md", "texto": "x", "imagem": image}
                        )
        self.assertFalse((self.vault / "Ideias/invalida.md").exists())

    def test_obsidian_recusa_anexo_existente(self):
        from unittest.mock import patch

        with tempfile.TemporaryDirectory() as folder:
            image_root = Path(folder) / "saida"
            task_dir = image_root / "12345678-task"
            task_dir.mkdir(parents=True)
            image = task_dir / "grafico.png"
            image.write_bytes(b"png")
            attachment_dir = self.vault / "Anexos"
            attachment_dir.mkdir()
            (attachment_dir / "12345678-grafico.png").write_bytes(b"anterior")
            with patch("central_ia.image_paths.IMAGE_ROOT", image_root):
                with self.assertRaises(ValueError):
                    self.tools.create(
                        {"caminho": "Ideias/novo.md", "texto": "x", "imagem": str(image)}
                    )
        self.assertEqual((self.vault / "Anexos/12345678-grafico.png").read_bytes(), b"anterior")

    def test_list_root_shows_folders_with_note_counts_and_notes(self):
        self.assertEqual(self.tools.list_folder({}), "Projeto/ (1 nota)\nCompras.md")

    def test_list_subfolder_and_trailing_slash(self):
        self.assertEqual(self.tools.list_folder({"caminho": "Projeto"}), "Banco de dados.md")
        self.assertEqual(self.tools.list_folder({"caminho": "Projeto/"}), "Banco de dados.md")

    def test_list_refuses_outside_hidden_and_missing(self):
        for bad in (
            "..",
            "C:/Windows",
            "/etc",
            ".obsidian",
            "copilot",
            "Inexistente",
            "Compras.md",
            7,
        ):
            with self.assertRaises(ValueError, msg=str(bad)):
                self.tools.list_folder({"caminho": bad})

    def test_list_truncates_at_50_and_says_so(self):
        for i in range(60):
            (self.vault / "Muitas").mkdir(exist_ok=True)
            (self.vault / "Muitas" / f"n{i:02}.md").write_text("x", encoding="utf-8")

        lines = self.tools.list_folder({"caminho": "Muitas"}).splitlines()

        self.assertEqual(len(lines), 51)
        self.assertEqual(lines[-1], "+10 itens omitidos")

    def test_list_depth_shows_indented_tree_in_one_call(self):
        self.assertEqual(
            self.tools.list_folder({"profundidade": 2}),
            "Projeto/ (1 nota)\n  Banco de dados.md\nCompras.md",
        )

    def test_list_rejects_invalid_depth(self):
        for bad in (0, 4, "x", None, True, 1.9, "2", float("inf")):
            with self.assertRaises(ValueError, msg=str(bad)):
                self.tools.list_folder({"profundidade": bad})

    def test_list_tree_skips_junction_pointing_outside_vault(self):
        with tempfile.TemporaryDirectory() as outside:
            Path(outside, "EXTERNO.md").write_text("x", encoding="utf-8")
            link = self.vault / "atalho"
            if os.name == "nt":
                import _winapi

                _winapi.CreateJunction(outside, str(link))
            else:
                link.symlink_to(outside, target_is_directory=True)
            try:
                tree = self.tools.list_folder({"profundidade": 3})
            finally:
                os.rmdir(link) if os.name == "nt" else link.unlink()

        self.assertNotIn("EXTERNO", tree)
        self.assertNotIn("atalho", tree)

    def test_list_empty_folder(self):
        (self.vault / "Vazia").mkdir()
        self.assertEqual(self.tools.list_folder({"caminho": "Vazia"}), "(pasta vazia)")


if __name__ == "__main__":
    unittest.main()
