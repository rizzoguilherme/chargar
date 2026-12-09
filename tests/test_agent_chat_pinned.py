"""Instruções permanentes do dono sobrevivem ao limite de turnos da memória curta."""

from central_ia.agent_chat import Conversation


class _Cliente:
    last_model = None

    def __init__(self) -> None:
        self.enviadas: list[list[dict]] = []

    def complete(self, messages: list[dict]) -> str:
        self.enviadas.append(messages)
        return "ok"


def test_instrucao_permanente_continua_no_sistema_apos_estourar_os_turnos() -> None:
    cliente = _Cliente()
    conversa = Conversation(cliente, max_turns=2)
    conversa.reply("daqui pra frente me chama de Chefe, combinado?")
    for i in range(5):
        conversa.reply(f"pergunta qualquer {i}")
    ultimo = cliente.enviadas[-1]
    assert not any("Chefe" in m["content"] for m in ultimo if m["role"] == "user")
    assert "Chefe" in ultimo[0]["content"]


def test_zerar_esquece_as_instrucoes_permanentes() -> None:
    cliente = _Cliente()
    conversa = Conversation(cliente)
    conversa.reply("a partir de agora responda sempre em uma linha")
    conversa.clear()
    conversa.reply("oi")
    assert "uma linha" not in cliente.enviadas[-1][0]["content"]


def test_fala_comum_nao_vira_instrucao() -> None:
    cliente = _Cliente()
    conversa = Conversation(cliente, max_turns=1)
    conversa.reply("qual a capital do Peru?")
    conversa.reply("e da Bolívia?")
    assert "Instruções permanentes" not in cliente.enviadas[-1][0]["content"]
