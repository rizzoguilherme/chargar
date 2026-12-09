"""Habilitação do transporte só após prova explícita, ligada ao binário e contrato."""

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from central_ia.live_proof import read_proof, write_proof


class LiveProofTests(unittest.TestCase):
    def test_gemini_prova_invalida_quando_chunk_js_muda(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            binary = root / "node.exe"
            binary.write_bytes(b"synthetic node")
            bundle = root / "bundle"
            bundle.mkdir()
            entry = bundle / "gemini.js"
            entry.write_text("synthetic entry")
            chunk = bundle / "chunk.js"
            chunk.write_text("synthetic chunk")
            command = (str(binary), str(entry))
            path = root / "proof.json"
            write_proof(path, command, name="gemini")
            self.assertTrue(read_proof(path, command, name="gemini"))
            chunk.write_text("updated chunk")
            self.assertFalse(read_proof(path, command, name="gemini"))

    def test_prova_vinculada_ao_executavel_e_argumentos(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            executable = root / "synthetic.exe"
            executable.write_bytes(b"synthetic executable")
            command = (str(executable),)
            path = root / "proof.json"
            write_proof(path, command)
            self.assertTrue(read_proof(path, command))
            self.assertFalse(read_proof(path, command, name="codex"))
            write_proof(path, command, name="codex")
            self.assertTrue(read_proof(path, command, name="codex"))
            self.assertFalse(read_proof(path, command))
            self.assertNotIn("synthetic executable", path.read_text())
            executable.write_bytes(b"updated executable")
            self.assertFalse(read_proof(path, command))

    def test_arquivo_ausente_ou_adulterado_nao_habilita(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            command = (str(root / "synthetic.exe"),)
            path = root / "proof.json"
            self.assertFalse(read_proof(path, command))
            path.write_text(json.dumps({"status": "available"}))
            self.assertFalse(read_proof(path, command))
