"""Testes do roteamento do grupo `tesouraria` no `code_mode.py` e registro de deploy."""

from __future__ import annotations

import re
import unicodedata
import unittest
from pathlib import Path

from central_ia.code_mode import (
    _BASE_GROUPS,
    _GROUP_KEYWORDS,
    _TOOL_GROUPS,
    HYBRID_SYSTEM_PROMPT,
)


def _norm(text: str) -> str:
    return "".join(
        c for c in unicodedata.normalize("NFKD", text.casefold()) if not unicodedata.combining(c)
    )


class TesourariaRoutingTests(unittest.TestCase):
    def test_tesouraria_group_registered_and_not_in_base_groups(self) -> None:
        self.assertIn("tesouraria", _TOOL_GROUPS)
        self.assertEqual(_TOOL_GROUPS["tesouraria"], {"tesouraria"})
        self.assertIn("tesouraria", _GROUP_KEYWORDS)
        self.assertNotIn("tesouraria", _BASE_GROUPS)

    def test_tesouraria_keywords_match_real_queries(self) -> None:
        pattern = _GROUP_KEYWORDS["tesouraria"]
        positives = [
            "qual o prazo de encerramento do exercício financeiro na cartilha 4.3?",
            "o que diz a macrofunção 02.03.18 sobre conta 11311.02.00 no SIAFI?",
            "como funciona retenção de tributos na fonte e conformidade dos registros de gestão?",
            "quais as regras de suprimento de fundos e restos a pagar da DCont?",
            "dúvida sobre empenho e liquidação na tesouraria da SEF",
            "Procure como pagar uma diária no SCDP",
            "Como fazer um pagamento de diária? Que documento preciso gerar?",
            "E a 218810232?",
            "como declarar retenção na EFD-Reinf e DCTFWeb?",
            "qual documento hábil e ordem bancária emitir na UG?",
        ]
        for sentence in positives:
            with self.subTest(sentence=sentence):
                self.assertIsNotNone(re.search(pattern, _norm(sentence)))

    def test_hybrid_system_prompt_instructs_tesouraria_lookup(self) -> None:
        self.assertIn("tesouraria_buscar", HYBRID_SYSTEM_PROMPT)
        self.assertIn("tesouraria_ler", HYBRID_SYSTEM_PROMPT)

    def test_agent_chat_retries_when_tesouraria_selected_but_not_called(self) -> None:
        from central_ia.agent_chat import Conversation

        calls: list[list[dict[str, object]]] = []

        class _FakeClient:
            def complete_message(self, messages, tools=None):
                calls.append(messages)
                if len(calls) == 1:
                    return {"content": "Resposta de memória sem consultar a base."}
                return {
                    "content": "Segundo [4.3 · p. 8], a conta 11311.02.00 indica saldo pendente."
                }

        class _FakeTools:
            def __init__(self) -> None:
                self.selected_groups = frozenset({"notion", "casa", "tesouraria"})
                self.executed_tools: frozenset[str] = frozenset()

            def definitions(self) -> list[dict[str, object]]:
                return []

            def run(self, name: str, arguments: str) -> str:
                return ""

        chat = Conversation(_FakeClient(), tools=_FakeTools())
        reply = chat.reply("O que significa saldo na conta 113110200?")
        self.assertEqual(len(calls), 2)
        self.assertIn("MAPA DE CARTILHAS DA TESOURARIA", calls[0][0]["content"])
        self.assertIn("tesouraria_buscar", calls[1][-1]["content"])
        self.assertIn("[4.3 · p. 8]", reply)

    def test_tesouraria_map_not_injected_for_non_tesouraria_messages(self) -> None:
        from central_ia.agent_chat import Conversation

        seen_system: list[str] = []

        class _FakeClient:
            def complete_message(self, messages, tools=None):
                seen_system.append(str(messages[0]["content"]))
                return {"content": "Luz acesa."}

        class _FakeTools:
            selected_groups = frozenset({"notion", "casa", "tuya"})
            executed_tools: frozenset[str] = frozenset()

            def definitions(self) -> list[dict[str, object]]:
                return []

            def run(self, name: str, arguments: str) -> str:
                return ""

        chat = Conversation(_FakeClient(), tools=_FakeTools())
        chat.reply("acende a luz da sala")
        self.assertEqual(len(seen_system), 1)
        self.assertNotIn("MAPA DE CARTILHAS DA TESOURARIA", seen_system[0])

    def test_tesouraria_keywords_do_not_match_unrelated_queries(self) -> None:
        pattern = _GROUP_KEYWORDS["tesouraria"]
        for sentence in (
            "abre o youtube e me manda um print",
            "acende a luz da sala",
            "lista minhas notas do obsidian",
            "siga as instruções da reunião",
            "hoje é 02.12.26",
            "gera uma gru para mim",
        ):
            with self.subTest(sentence=sentence):
                self.assertIsNone(re.search(pattern, _norm(sentence)))

    def test_deploy_files_include_tesouraria_modules_and_service(self) -> None:
        repo = Path(__file__).resolve().parent.parent
        deploy_script = (repo / "deploy" / "reimplantar-e5.sh").read_text(encoding="utf-8")
        self.assertIn("central_ia/tesouraria_rag.py", deploy_script)
        self.assertIn("central_ia/tesouraria_tools.py", deploy_script)
        service = repo / "deploy" / "central-ia-mcp-tesouraria.service"
        self.assertTrue(service.is_file())
        unit_text = service.read_text(encoding="utf-8")
        self.assertIn("TESOURARIA_DB=", unit_text)
        self.assertIn("MCP_PORT=8716", unit_text)
        other_ports = []
        for other in (repo / "deploy").glob("*.service"):
            if other == service:
                continue
            for match in re.finditer(r"PORT=(\d+)", other.read_text(encoding="utf-8")):
                other_ports.append((other.name, match.group(1)))
        self.assertFalse(
            any(port == "8716" for _, port in other_ports),
            msg=f"porta 8716 colidiu com: {other_ports}",
        )


if __name__ == "__main__":
    unittest.main()
