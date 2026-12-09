"""Comandos fixos do PC, sem executar nenhum comando real."""

import subprocess
from unittest.mock import Mock

import pytest

from central_ia.pc_tools import PcTools


def _pc(**kwargs):
    run = Mock(return_value=subprocess.CompletedProcess([], 0, "", ""))
    return PcTools(run=run, is_maestri_running=lambda: False, **kwargs), run


def test_desligar_roda_comando_fixo():
    """Shutdown só recebe argumentos constantes."""
    pc, run = _pc()
    assert "60" in pc.tools()["pc_desligar"].handler({})
    assert run.call_args.args[0] == [
        "shutdown",
        "/s",
        "/t",
        "60",
        "/c",
        "Desligar pedido pelo Chargar",
    ]
    assert not run.call_args.kwargs.get("shell", False)


@pytest.mark.parametrize("tool", ["pc_desligar", "maestri_abrir"])
def test_ignora_argumentos_do_modelo(tool):
    """Nenhum argumento externo chega ao runner."""
    pc, run = _pc()
    pc.tools()[tool].handler({"comando": "malicioso", "tempo": 0})
    assert "malicioso" not in str(run.call_args)


def test_desligar_repetido_nao_roda_duas_vezes():
    """A janela de desligamento não pode ser reiniciada por uma rajada."""
    pc, run = _pc()
    pc.tools()["pc_desligar"].handler({})
    pc.tools()["pc_desligar"].handler({})
    assert run.call_count == 1


def test_cancelar_sem_desligamento_pendente_nao_levanta():
    """Shutdown /a sem pedido retorna resposta normal sanitizada."""
    pc, run = _pc()
    run.return_value = subprocess.CompletedProcess([], 1116, "segredo", "segredo")
    answer = pc.tools()["pc_cancelar_desligamento"].handler({})
    assert "pendente" in answer
    assert "segredo" not in answer
    assert run.call_args.args[0] == ["shutdown", "/a"]


def test_maestri_ja_aberto_nao_roda_schtasks():
    """Processo já aberto evita segunda instância."""
    run = Mock()
    pc = PcTools(run=run, is_maestri_running=lambda: True)
    assert "já aberto" in pc.tools()["maestri_abrir"].handler({})
    run.assert_not_called()


def test_maestri_rajada_respeita_intervalo():
    """A próxima abertura só é admitida após 120 segundos."""
    now = [0.0]
    pc, run = _pc(clock=lambda: now[0])
    for _ in range(2):
        pc.tools()["maestri_abrir"].handler({})
    assert run.call_count == 1
    assert run.call_args.args[0] == ["schtasks", "/run", "/tn", "Central IA - Maestri"]
    now[0] = 120.0
    pc.tools()["maestri_abrir"].handler({})
    assert run.call_count == 2


def test_maestri_tarefa_inexistente_responde_sem_detalhes():
    """Falha operacional nunca devolve stdout ou stderr."""
    pc, run = _pc()
    run.return_value = subprocess.CompletedProcess([], 1, "segredo", "segredo")
    assert (
        pc.tools()["maestri_abrir"].handler({})
        == "Não consegui abrir o Maestri. Confira a tarefa agendada."
    )


@pytest.mark.parametrize("platform, exposed", [("win32", True), ("linux", False)])
def test_servidor_registra_pc_so_no_windows(monkeypatch, platform, exposed):
    """A e5 Linux nunca oferece os comandos de energia do PC."""
    from central_ia.mcp_http_server import _optional_modules

    monkeypatch.setattr("sys.platform", platform)
    assert ("pc_desligar" in _optional_modules({})) is exposed


def test_maestri_detecta_processo_exato_sem_comando_do_modelo():
    """A consulta fixa ao tasklist identifica Maestri.exe pelo nome completo."""
    run = Mock(return_value=subprocess.CompletedProcess([], 0, '"Maestri.exe","42"', ""))
    pc = PcTools(run=run)
    assert "já aberto" in pc.open_maestri({})
    assert run.call_args.args[0] == [
        "tasklist",
        "/fi",
        "IMAGENAME eq Maestri.exe",
        "/fo",
        "csv",
        "/nh",
    ]


def test_comando_indisponivel_nao_expoe_detalhes():
    """Exceções do sistema são convertidas em mensagem fixa."""
    pc, run = _pc()
    run.side_effect = OSError("segredo")
    with pytest.raises(ValueError, match="^Comando do PC indisponível.$"):
        pc.shutdown({})


def test_cancelar_libera_novo_desligamento():
    """Um cancelamento bem-sucedido encerra a janela local."""
    pc, run = _pc()
    pc.shutdown({})
    pc.cancel_shutdown({})
    pc.shutdown({})
    assert run.call_count == 3
