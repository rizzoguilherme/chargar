"""Harness do laboratório: pilha real do Chargar com backends falsos e modelo roteirizado."""

from pathlib import Path
from unittest.mock import Mock

from central_ia.agent_chat import Conversation
from central_ia.arquivo_sessao import MESSAGE_CHARS
from central_ia.write_gate import WriteGate
from lab_uso import Dono, montar_sessao
from lab_uso_fakes import ModeloRoteirizado


def test_dono_conversa_e_confirma_sem_pedido(tmp_path: Path) -> None:
    modelo = ModeloRoteirizado(["Oi! Tudo certo por aqui."])
    with montar_sessao(modelo, tmp_path, sandbox=None) as sessao:
        assert sessao.dono.dizer("oi") == "Oi! Tudo certo por aqui."
        assert "Não há pedido de escrita pendente" in sessao.dono.dizer("CONFIRMO ESCRITA")


def test_sessao_expoe_ferramentas_reais_sobre_backends_falsos(tmp_path: Path) -> None:
    modelo = ModeloRoteirizado(["ok"])
    with montar_sessao(modelo, tmp_path, sandbox=None) as sessao:
        assert {"notion_buscar", "notion_criar_pagina"} <= set(sessao.ferramentas)
        assert any(nome.startswith("obsidian_") for nome in sessao.ferramentas)
        assert (sessao.cofre / "Receitas" / "Pesto.md").exists()


def test_confirmar_retoma_sem_gravar_a_proxima_parte_automaticamente() -> None:
    avisos, relogio = [], [1000.0]
    gate = WriteGate(clock=lambda: relogio[0])
    gate.bind(lambda text: avisos.append(text) or len(avisos))
    conversation = Mock(spec=Conversation)
    execute = Mock(return_value="ok")

    def reply(text, *, max_chars=4096, continue_turn=False):
        with gate.track_turn(text, continuation=continue_turn):
            if execute.call_count < 2:
                gate.request("casa", "obsidian_criar", {"parte": execute.call_count}, execute)
                return "Aguardo a confirmação."
            return "Todas as partes concluídas."

    conversation.reply.side_effect = reply
    dono = Dono(conversation, gate, avisos, relogio)
    dono.dizer("Crie as notas a e b")
    execute.assert_not_called()
    assert "cartão" in dono.dizer("CONFIRMO ESCRITA")
    execute.assert_not_called()
    resposta = dono.aprovar()
    assert execute.call_count == 1
    assert len(avisos) == 2
    assert "Gravado: ok" in resposta and "Aguardo a confirmação." in resposta
    continuation = conversation.reply.call_args
    assert "Crie as notas a e b" in continuation.args[0]
    assert continuation.kwargs == {"max_chars": MESSAGE_CHARS, "continue_turn": True}
    assert gate.take_continuation() is None
    assert "Todas as partes concluídas." in dono.aprovar()
    assert execute.call_count == 2
    assert dono.transcricao[-2] == ("[clique em Confirmar]", resposta)


def test_cancelar_nao_retoma_a_conversa() -> None:
    gate = WriteGate()
    gate.bind(lambda _: None)
    execute = Mock()
    with gate.track_turn("Crie as notas a e b"):
        gate.request("casa", "obsidian_criar", {}, execute)
    conversation = Mock(spec=Conversation)
    dono = Dono(conversation, gate, [], [1000.0])
    assert "cancelado" in dono.dizer("CANCELAR ESCRITA")
    conversation.reply.assert_not_called()
    execute.assert_not_called()
