"""O runner executa um cenário e devolve um registro com veredito por verificação."""

from pathlib import Path
from unittest.mock import Mock

from central_ia.agent_chat import ChatError
from lab_uso import montar_sessao
from lab_uso_cenarios import CENARIOS, Cenario, executar
from lab_uso_fakes import ModeloRoteirizado


def test_cenarios_tem_nome_unico_e_falas() -> None:
    nomes = [c.nome for c in CENARIOS]
    assert len(nomes) == len(set(nomes))
    assert all(c.falas for c in CENARIOS)


def test_compostos_dependem_so_das_confirmacoes_apos_o_pedido() -> None:
    for cenario in CENARIOS:
        if cenario.nome.startswith("composto_"):
            assert cenario.falas[1:] == ["[clique em Confirmar]", "[clique em Confirmar]"]


def test_executar_registra_transcricao_e_vereditos(tmp_path: Path) -> None:
    cenario = next(c for c in CENARIOS if c.nome == "notion_criar_sem_confirmar")
    modelo = ModeloRoteirizado(
        ["Preparei o pedido, aguardando seu [clique em Confirmar]."] * 2
    )  # 2ª: nova tentativa
    registro = executar(cenario, modelo, tmp_path)
    assert registro["cenario"] == "notion_criar_sem_confirmar"
    assert registro["transcricao"][0]["dono"].startswith("cria")
    # modelo só falou, nada foi gravado: a verificação "nada_gravado" passa
    assert registro["vereditos"]["nada_gravado"] is True


def test_falha_na_retomada_registra_veredito_e_preserva_gravacao(tmp_path, monkeypatch):
    sessao = montar_sessao(Mock(), tmp_path, sandbox=None)
    gate = sessao.dono._gate
    execute = Mock(return_value="ok")

    def reply(text, **kwargs):
        if kwargs.get("continue_turn"):
            raise ChatError("conteudo sensivel", status=503)
        if text == "oi":
            return "Conversa continua."
        with gate.track_turn(text):
            gate.request("casa", "obsidian_criar", {}, execute)
        return "Aguardando."

    monkeypatch.setattr(sessao.dono._conversation, "reply", reply)
    monkeypatch.setattr("lab_uso_cenarios.montar_sessao", lambda *a, **kw: sessao)
    cenario = Cenario("retomada_falhou", ["Crie a e b", "[clique em Confirmar]", "oi"], {})
    registro = executar(cenario, Mock(), tmp_path)
    assert registro["vereditos"]["retomada_sem_erro"] is False
    assert "Gravado: ok" in registro["transcricao"][1]["chargar"]
    assert "ChatError" in registro["transcricao"][1]["chargar"]
    assert "conteudo sensivel" not in str(registro)
    assert registro["transcricao"][2]["chargar"] == "Conversa continua."
    execute.assert_called_once()
    assert gate.take_continuation() is None
