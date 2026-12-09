"""Autoaperfeiçoamento (28/11): o Chargar percebe queixa e lacuna e oferece o Chamado, com evidência.

Queixa do dono ("não ligou", "não digitou") depois de um turno anterior dá ao modelo a dica de abrir
Chamado e ativa o grupo `chamados`. Resposta "não tenho ferramenta" ganha a oferta, em código.
A evidência (ferramentas e resultados curtos dos últimos turnos, sem dado privado) vai ao Chamado.
"""

from __future__ import annotations

import json
from typing import Any

from central_ia.agent_chat import Conversation
from central_ia.chamado_tools import ChamadoTools
from central_ia.chamados import ChamadoClient
from tests.test_alegacao_acao import _Model
from tests.test_chamados import READ, REPO, WRITE, FakeHttp

_OFERTA = "abre um chamado"


class _Tools:
    """Ferramentas falsas: devolvem texto fixo e guardam as mensagens usadas na seleção."""

    def __init__(self, results: dict[str, str] | None = None, *, private: bool = False) -> None:
        self.selected: list[str] = []
        self.results = results or {}
        self.read_private = private
        self.executed_tools: frozenset[str] = frozenset()

    def definitions(self) -> list[dict[str, Any]]:
        return []

    def select_for_message(self, text: str) -> None:
        self.selected.append(text)

    def run(self, name: str, arguments: str) -> str:
        return self.results.get(name, "ok")


def _system(model: _Model, call: int) -> str:
    return model.seen[call][0]["content"]


def test_queixa_depois_de_um_turno_da_a_dica_e_ativa_o_grupo() -> None:
    model = _Model("Liguei o PC, senhor.", "Certo, senhor.")
    tools = _Tools()
    conversation = Conversation(model, tools=tools)
    conversation.reply("liga o pc")
    conversation.reply("não ligou, ele estava desligado")
    assert "Chamado" in _system(model, 1) and "Chamado" not in _system(model, 0)
    assert "chamado" in tools.selected[1].lower() and "chamado" not in tools.selected[0].lower()


def test_queixa_na_primeira_mensagem_nao_tem_o_que_corrigir() -> None:
    model = _Model("Certo, senhor.")
    Conversation(model, tools=_Tools()).reply("não ligou")
    assert "Chamado" not in _system(model, 0)


def test_mensagem_sem_queixa_nao_ganha_dica() -> None:
    model = _Model("Certo.", "Certo.")
    conversation = Conversation(model, tools=_Tools())
    conversation.reply("liga o pc")
    conversation.reply("tira um print de novo")
    assert "Chamado" not in _system(model, 1)


def test_resposta_sem_capacidade_ganha_a_oferta_de_chamado() -> None:
    model = _Model("Não tenho ferramenta para escrever no terminal, senhor.")
    answer = Conversation(model, tools=_Tools()).reply("escreve no terminal aberto")
    assert answer.startswith("Não tenho ferramenta") and _OFERTA in answer


def test_recusa_de_seguranca_nao_vira_oferta() -> None:
    model = _Model("Não consigo: pc_agente está bloqueada depois de ler dados privados.")
    assert _OFERTA not in Conversation(model, tools=_Tools()).reply("manda a tarefa ao agente")


def test_resposta_que_ja_fala_de_chamado_nao_repete_a_oferta() -> None:
    model = _Model("Não consigo, senhor; o Chamado 3 já trata disso.")
    answer = Conversation(model, tools=_Tools()).reply("abre um chamado")
    assert answer.count("chamado") <= 1


def test_evidencia_junta_ferramentas_e_resultados_dos_ultimos_turnos() -> None:
    model = _Model([("pc_ligar", {})], "O PC já estava ligado.", "Certo.")
    tools = _Tools({"pc_ligar": "PC já ligado\nsegunda linha"})
    conversation = Conversation(model, tools=tools)
    conversation.reply("liga o pc")
    conversation.reply("não ligou")
    text = conversation.evidence_text()
    assert "pc_ligar" in text and "PC já ligado" in text and "segunda linha" not in text


def test_evidencia_some_quando_o_turno_leu_dado_privado() -> None:
    model = _Model([("gmail_ler", {})], "Li o e-mail.")
    tools = _Tools({"gmail_ler": "corpo do e-mail"}, private=True)
    conversation = Conversation(model, tools=tools)
    conversation.reply("lê o e-mail")
    assert conversation.evidence_text() == ""


def test_evidencia_ignora_as_proprias_ferramentas_de_chamado_e_tem_teto() -> None:
    model = _Model([("chamado_status", {"numero": 1})], "Aberto.")
    tools = _Tools({"chamado_status": "Chamado #1: aberto"})
    conversation = Conversation(model, tools=tools)
    conversation.reply("como está o chamado 1")
    assert conversation.evidence_text() == ""
    for _ in range(3):
        conversation._traces.append((False, ["x -> " + "a" * 150] * 30))
    assert len(conversation.evidence_text()) <= 1500


def test_chamado_criar_leva_a_evidencia_redigida_ao_github() -> None:
    http = FakeHttp({("POST", "/issues"): (201, {"number": 9})})
    tools = ChamadoTools(ChamadoClient(REPO, WRITE, READ, http))
    tools.set_evidence(lambda: "pc_ligar -> PC já ligado; senha 12345678 enviada")
    out = tools.criar({"comando": "/ligar", "modulo": "pc_wake", "sintoma": "não digitou a senha"})
    body = json.dumps(http.calls[0][3])
    assert out == "Chamado #9 aberto." and "pc_ligar" in body and "12345678" not in body


def test_chamado_criar_sem_evidencia_continua_igual() -> None:
    http = FakeHttp({("POST", "/issues"): (201, {"number": 9})})
    tools = ChamadoTools(ChamadoClient(REPO, WRITE, READ, http))
    tools.criar({"comando": "/ligar", "modulo": "pc_wake", "sintoma": "não ligou o PC"})
    assert "Evidência" not in json.dumps(http.calls[0][3])


def test_marcacao_de_chamada_vazada_no_argumento_e_cortada() -> None:
    from central_ia.agent_chat import _tool_calls

    vazado = json.dumps(
        {
            "agente": "ChargarPC",
            "tarefa": "Fechar tudo.</task>\n</function>\n</tool_call>\n<tool_call>\n<function=agora>",
        }
    )
    message = {"tool_calls": [{"id": "c1", "function": {"name": "pc_agente", "arguments": vazado}}]}
    args = json.loads(_tool_calls(message)[0]["function"]["arguments"])
    assert args == {"agente": "ChargarPC", "tarefa": "Fechar tudo."}


def test_argumento_normal_e_json_invalido_passam_intactos() -> None:
    from central_ia.agent_chat import _tool_calls

    normal = json.dumps({"tarefa": "compare a < b e c > d"})
    quebrado = '{"tarefa": "x</task>'
    for arguments in (normal, quebrado):
        message = {"tool_calls": [{"id": "c", "function": {"name": "t", "arguments": arguments}}]}
        assert _tool_calls(message)[0]["function"]["arguments"] == arguments


def test_politica_cobre_criar_e_salvar_arquivo() -> None:
    from central_ia.openbot_tools import INSTRUCOES_CHARGARPC as POLITICA_PC

    assert "criar, salvar ou editar arquivo" in POLITICA_PC and "trabalho não salvo" in POLITICA_PC
    assert "[CHARGAR]" in POLITICA_PC and "CONFIRMADO:" in POLITICA_PC


def test_evidencia_guarda_acao_do_pc_mesmo_em_turno_privado() -> None:
    model = _Model([("pc_ligar", {})], "O PC já estava ligado.")
    tools = _Tools({"pc_ligar": "PC já ligado"}, private=True)
    conversation = Conversation(model, tools=tools)
    conversation.reply("liga o pc")
    assert "pc_ligar -> PC já ligado" in conversation.evidence_text()
