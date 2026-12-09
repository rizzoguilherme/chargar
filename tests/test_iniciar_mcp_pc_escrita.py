"""Confere que o script do PC passa o token de escrita (arquivo dedicado) ao servidor MCP."""

import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "iniciar-mcp-pc.ps1"


class IniciarMcpPcEscritaTest(unittest.TestCase):
    def test_passa_token_de_escrita_so_se_arquivo_existir(self) -> None:
        texto = SCRIPT.read_text(encoding="utf-8")
        self.assertIn("'mcp_chargar_escrita.key'", texto)
        self.assertIn("$env:MCP_WRITE_TOKEN_FILE = $escrita", texto)
        bloco = texto.split("$escrita = ", 1)[1].split("$env:OBSIDIAN_VAULT", 1)[0]
        self.assertIn("Test-Path -LiteralPath $escrita -PathType Leaf", bloco)
        self.assertNotIn("mcp_casa.key", bloco)


if __name__ == "__main__":
    unittest.main()
