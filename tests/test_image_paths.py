"""Testes para resolução comum e limites de imagens da ponte."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from central_ia.bridge_types import MAX_FILE_BYTES
from central_ia.image_paths import IMAGE_MIME_TYPES, IMAGE_ROOT, resolve_image


class ImagePathsTests(unittest.TestCase):
    """Guarda do caminho e do tamanho aceito para imagens."""

    def test_rejeita_traversal_windows_e_caminho_de_prefixo_parecido(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder) / "saida"
            root.mkdir()
            with patch("central_ia.image_paths.IMAGE_ROOT", root):
                for bad in (
                    r"var\ponte\saida\..\x.png",
                    "var/ponte/saida/../x.png",
                    "var/ponte/saida_x/a.png",
                    str(Path(folder) / "fora.png"),
                    "ausente.png",
                ):
                    with self.subTest(path=bad), self.assertRaises(ValueError):
                        resolve_image(bad)

    def test_rejeita_symlink_no_arquivo_e_na_pasta(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder) / "saida"
            real_dir = root / "real"
            real_dir.mkdir(parents=True)
            image = real_dir / "a.png"
            image.write_bytes(b"png")
            file_link = root / "link.png"
            dir_link = root / "atalho"
            file_link.write_bytes(b"png")
            dir_link.mkdir()
            (dir_link / "a.png").write_bytes(b"png")
            original_is_symlink = Path.is_symlink

            def marked_symlink(path):
                return path in {file_link, dir_link} or original_is_symlink(path)

            with patch("central_ia.image_paths.IMAGE_ROOT", root):
                with patch.object(Path, "is_symlink", marked_symlink):
                    for linked in (file_link, dir_link / "a.png"):
                        with self.subTest(path=linked.name), self.assertRaises(ValueError):
                            resolve_image(str(linked))

    def test_rejeita_arquivo_acima_do_limite(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder) / "saida"
            root.mkdir()
            image = root / "grande.png"
            image.write_bytes(b"x" * (MAX_FILE_BYTES + 1))
            with patch("central_ia.image_paths.IMAGE_ROOT", root):
                with self.assertRaises(ValueError):
                    resolve_image(str(image))

    def test_tipos_mime_sao_fixos(self):
        self.assertEqual(
            IMAGE_MIME_TYPES,
            {
                ".png": "image/png",
                ".jpg": "image/jpeg",
                ".jpeg": "image/jpeg",
                ".webp": "image/webp",
            },
        )

    def test_root_e_absoluta(self):
        self.assertTrue(IMAGE_ROOT.is_absolute())


class UltimaImagemTests(unittest.TestCase):
    """`ultima` escolhe a imagem mais recente da saída; sem imagem, recusa."""

    def test_ultima_escolhe_a_mais_recente_e_sem_imagem_recusa(self):
        import os

        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw).resolve() / "var" / "ponte" / "saida"
            (root / "t1").mkdir(parents=True)
            (root / "t2").mkdir()
            with patch("central_ia.image_paths.IMAGE_ROOT", root):
                with self.assertRaises(ValueError):
                    resolve_image("ultima")
                velha, nova = root / "t1" / "a.png", root / "t2" / "b.png"
                velha.write_bytes(b"x")
                nova.write_bytes(b"y")
                os.utime(velha, (1, 1))
                self.assertEqual(resolve_image("ultima"), nova.resolve())
                self.assertEqual(resolve_image("Última"), nova.resolve())
