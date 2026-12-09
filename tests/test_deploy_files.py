"""Confere os arquivos de implantação do RAG: sem porta aberta, sem segredo inline, sem IP no git."""

import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RAG_UNITS = (
    "central-ia-mcp-memoria.service",
    "central-ia-rag-embed.service",
    "central-ia-rag-rerank.service",
    "central-ia-rag-refresh.service",
    "central-ia-rag-refresh.timer",
)


class DeployFilesTests(unittest.TestCase):
    def test_rag_units_listen_only_on_localhost_and_hold_no_inline_secret(self):
        for name in RAG_UNITS:
            text = (ROOT / "deploy" / name).read_text(encoding="utf-8")
            self.assertNotIn(".".join("0000"), text, name)  # endereço de todas as interfaces
            self.assertIsNone(
                re.search(r"(?i)(token|password|senha|secret)\s*=\s*[^\s]", text), name
            )
            if "--port" in text:
                self.assertIn("--host 127.0.0.1", text, name)

    def test_memoria_service_uses_token_file_and_localhost(self):
        text = (ROOT / "deploy" / "central-ia-mcp-memoria.service").read_text(encoding="utf-8")

        self.assertIn("Environment=MCP_HOST=127.0.0.1", text)
        self.assertIn("MCP_TOKEN_FILE=", text)
        self.assertIn("MEMORIA_DB=", text)

    def test_sync_script_has_no_ip_literal_and_does_not_use_batchmode(self):
        text = (ROOT / "scripts" / "sincronizar-cofre.ps1").read_text(encoding="utf-8")

        self.assertIsNone(re.search(r"\b\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3}\b", text))
        self.assertNotIn("BatchMode", text)
        self.assertIn("hosts-tailscale.txt", text)
        self.assertIn("StartsWith('.')", text)  # pastas ocultas fora da cópia
        self.assertIn("set -e", text)  # falha ao trocar a pasta não pode ser mascarada

    def test_servers_example_uses_token_file_never_inline_token(self):
        servers = json.loads(
            (ROOT / "deploy" / "chargar-mcp-servers.example.json").read_text(encoding="utf-8")
        )

        self.assertIn("memoria", {s["name"] for s in servers})
        for server in servers:
            self.assertIn("token_file", server)
            self.assertNotIn("token", server)

    def test_reimplantar_copies_the_new_modules(self):
        text = (ROOT / "deploy" / "reimplantar-e5.sh").read_text(encoding="utf-8")

        self.assertIn("central_ia/memoria_tools.py", text)
        self.assertIn("central_ia/telegram_media.py", text)
        self.assertIn("central_ia/telegram.py ", text)
        self.assertIn("central_ia/rag.py", text)
        self.assertIn("central_ia/search_dates.py", text)
        self.assertIn("central_ia/calendar_google_tools.py", text)
        for name in (
            "google_common",
            "gmail_google_tools",
            "drive_google_tools",
            "sheets_google_tools",
            "tasks_google_tools",
            "chamado_redacao",
            "chamados",
            "chamado_tools",
        ):
            self.assertIn(f"central_ia/{name}.py", text)

    def test_servers_example_has_cloud_servers_with_token_file_and_expected_headers(self):
        servers = {
            s["name"]: s
            for s in json.loads(
                (ROOT / "deploy" / "chargar-mcp-servers.example.json").read_text(encoding="utf-8")
            )
        }

        for name in ("tavily", "exa", "firecrawl", "context7", "zapier"):
            self.assertTrue(servers[name]["cloud"], name)
            self.assertEqual(
                servers[name]["token_file"], f"/home/ubuntu/central-ia/.env/{name}.key", name
            )
            self.assertTrue(servers[name]["url"].startswith("https://"), name)
        self.assertEqual((servers["exa"]["header"], servers["exa"]["scheme"]), ("x-api-key", ""))
        for name in ("casa", "e2", "memoria"):
            self.assertNotIn("cloud", servers[name], name)

    def test_deploy_nao_copia_chaves(self):
        text = (ROOT / "deploy" / "reimplantar-e5.sh").read_text(encoding="utf-8")

        self.assertIsNone(re.search(r"\.env/\S*\.key", text))  # a chave do SSH não conta
        self.assertNotIn(".env/", text.replace(".env/hosts-tailscale.txt", ""))
        self.assertIn("central_ia/mcp_client.py", text)
        self.assertIn("central_ia/mcp_budget.py", text)


class BridgeDeployTests(unittest.TestCase):
    def test_deploy_copia_modulos_da_ponte(self):
        text = (ROOT / "deploy" / "reimplantar-e5.sh").read_text(encoding="utf-8")

        for module in ("bridge_types", "bridge_client", "agent_tools", "image_paths"):
            self.assertIn(f"central_ia/{module}.py", text)


if __name__ == "__main__":
    unittest.main()
