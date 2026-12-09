"""Testes para os contratos em central_ia/adapters.py."""

import unittest
from dataclasses import FrozenInstanceError
from central_ia.adapters import Agent, AgentReply


class TestAdapters(unittest.TestCase):
    """Testes para as classes e protocolos de adapters."""

    def test_agent_reply_defaults(self) -> None:
        """Verifica se os valores padrão de AgentReply estão corretos."""
        reply = AgentReply(status="ok")
        self.assertTrue(reply.terminated)
        self.assertIsNone(reply.content)
        self.assertIsNone(reply.session_id)
        self.assertIsNone(reply.error_code)
        self.assertIsNone(reply.model)

    def test_agent_reply_e_imutavel(self) -> None:
        """Verifica se AgentReply é imutável (frozen=True)."""
        reply = AgentReply(status="ok")
        with self.assertRaises(FrozenInstanceError):  # type: ignore
            reply.status = "x"  # type: ignore

    def test_agent_reply_igualdade_por_valor(self) -> None:
        """Verifica se a igualdade de AgentReply é baseada nos valores."""
        reply1 = AgentReply(status="ok", content="oi")
        reply2 = AgentReply(status="ok", content="oi")
        reply3 = AgentReply(status="erro", content="oi")

        self.assertEqual(reply1, reply2)
        self.assertNotEqual(reply1, reply3)

    def test_agent_aceita_implementacao_estrutural(self) -> None:
        """Verifica se o protocolo Agent aceita implementações estruturais."""

        class FakeAgent:
            name: str = "fake"

            def invoke(self, prompt: str, timeout: float) -> AgentReply:
                return AgentReply(status="ok", content=f"echo: {prompt}")

        def call_agent(agent: Agent, prompt: str, timeout: float) -> AgentReply:
            return agent.invoke(prompt, timeout)

        fake = FakeAgent()
        # O teste de tipo estático (mypy) passaria aqui.
        # Em runtime, garantimos que o protocolo funciona.
        result = call_agent(fake, "olá", 1.0)
        self.assertEqual(result.status, "ok")
        self.assertEqual(result.content, "echo: olá")
        self.assertEqual(fake.name, "fake")


if __name__ == "__main__":
    unittest.main()
