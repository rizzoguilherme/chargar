import unittest

from central_ia.agent_chat import PERSONA, SYSTEM_PROMPT
from central_ia.brief import estimate_tokens
from central_ia.code_mode import CODE_MODE_SYSTEM_PROMPT, HYBRID_SYSTEM_PROMPT

_PROMPTS = {
    "conversa": SYSTEM_PROMPT,
    "hibrido": HYBRID_SYSTEM_PROMPT,
    "codigo": CODE_MODE_SYSTEM_PROMPT,
}


class PersonaTests(unittest.TestCase):
    def test_every_mode_carries_the_secretary_persona(self):
        for mode, prompt in _PROMPTS.items():
            self.assertIn(PERSONA, prompt, mode)
        self.assertIn("secretário", PERSONA)

    def test_safety_rules_survive_the_persona(self):
        for mode, prompt in _PROMPTS.items():
            for rule in ("CONFIRMO ou REPROVAR", "/modelo", "Não invente dados"):
                self.assertIn(rule, prompt, f"{mode}: {rule}")

    def test_persona_never_claims_actions_it_did_not_take(self):
        self.assertIn("nunca diga que fez algo que não fez", PERSONA.lower())

    def test_persona_admits_it_cannot_create_or_change_anything_yet(self):
        text = PERSONA.lower()
        self.assertIn("ainda não cria nem altera lembretes nem eventos", text)
        self.assertNotIn("notas", text)
        self.assertIn("em vez de prometer", text)

    def test_persona_does_not_ask_for_a_ritual_acknowledgement(self):
        self.assertNotIn("o que entendeu", PERSONA.lower())

    def test_chat_only_prompt_does_not_claim_query_capabilities(self):
        text = SYSTEM_PROMPT.lower()
        self.assertIn("você só conversa", text)
        for claim in ("consulta hora", "consulta agenda", "você consulta"):
            self.assertNotIn(claim, text)

    def test_persona_addresses_the_operator_as_senhor_with_a_jarvis_style(self):
        text = PERSONA.lower()
        self.assertIn("senhor", text)
        self.assertIn("jarvis", text)
        self.assertNotIn("trata por você", text)

    def test_persona_only_offers_what_it_can_do(self):
        self.assertIn("só ofereça o que consegue", PERSONA.lower())

    def test_persona_stays_small(self):
        self.assertLess(estimate_tokens(PERSONA), 150)

    def test_tool_modes_tell_the_model_to_call_the_create_tool_without_asking(self):
        for prompt in (HYBRID_SYSTEM_PROMPT, CODE_MODE_SYSTEM_PROMPT):
            self.assertIn("chame logo a ferramenta, sem perguntar antes", prompt)
            self.assertIn("quem pede a confirmação ao operador é o sistema", prompt)
            self.assertIn("sem chamada, nada aconteceu", prompt)
            self.assertNotIn("CONFIRMO ESCRITA", prompt)
        self.assertNotIn("ferramenta de criação", SYSTEM_PROMPT)


if __name__ == "__main__":
    unittest.main()
