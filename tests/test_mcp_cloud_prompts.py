"""Task 8 (d): ferramenta local `pensar` e orientação de uso da nuvem nos prompts."""

import pytest

from central_ia.agent_tools import thinking_tools


def test_conversation_prompts_explain_that_system_sends_requested_audio():
    from central_ia.agent_chat import SYSTEM_PROMPT
    from central_ia.code_mode import CODE_MODE_SYSTEM_PROMPT, HYBRID_SYSTEM_PROMPT

    for prompt in (SYSTEM_PROMPT, CODE_MODE_SYSTEM_PROMPT, HYBRID_SYSTEM_PROMPT):
        assert (
            "Quando o dono pedir resposta em áudio, o sistema converte seu texto em voz e envia."
            in prompt
        )
        assert "Nunca diga que não consegue falar; escreva a resposta normalmente." in prompt


def test_pensar_local_sem_rede():
    description, schema, run = thinking_tools()["pensar"]

    assert (
        run({"passos": ["ler a nota", "somar", "responder"]})
        == "1. ler a nota\n2. somar\n3. responder"
    )
    assert "passos" in schema["properties"]
    assert "rede" not in run({"passos": ["a"]})


@pytest.mark.parametrize("arguments", [{}, {"passos": "texto"}, {"passos": []}, {"passos": [1]}])
def test_pensar_argumentos_invalidos(arguments):
    _, _, run = thinking_tools()["pensar"]

    assert run(arguments).startswith("Informe")


def test_prompts_orientam_uso_da_nuvem():
    from central_ia.code_mode import CODE_MODE_SYSTEM_PROMPT, HYBRID_SYSTEM_PROMPT

    for prompt in (CODE_MODE_SYSTEM_PROMPT, HYBRID_SYSTEM_PROMPT):
        assert "pedido explícito" in prompt and "100 tasks" in prompt
        assert "pergunta pública" in prompt
        assert "pensar" in prompt
