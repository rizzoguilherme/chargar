"""Sessões de agente: argv por nível, retomada da mesma sessão, pastas e estados."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from central_ia import agente_sessoes as mod
from central_ia import arquivos_tools
from central_ia.agente_sessoes import AGY_OFF, AgenteSessoes
from central_ia.write_gate import is_write_tool

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="caminhos do Windows")


@pytest.fixture(autouse=True)
def _ambiente(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(
        arquivos_tools, "_BLOCKED_PARTS", arquivos_tools._BLOCKED_PARTS - {"appdata"}
    )
    monkeypatch.setattr(mod, "USAGE_FILE", tmp_path / "uso.jsonl")
    monkeypatch.setattr(mod, "_command", lambda exe: [exe])


class _Fake:
    def __init__(self, stdout: str = "", returncode: int = 0, escrever: str | None = None) -> None:
        self.calls: list[tuple[list[str], dict[str, Any]]] = []
        self.stdout, self.returncode, self.escrever = stdout, returncode, escrever

    def __call__(self, argv: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        self.calls.append((argv, kwargs))
        if self.escrever is not None and "-o" in argv:
            Path(argv[argv.index("-o") + 1]).write_text(self.escrever, encoding="utf-8")
        return subprocess.CompletedProcess(argv, self.returncode, self.stdout, "")


def _claude_json(sid: str = "sid-1", result: str = "feito") -> str:
    return json.dumps({"result": result, "session_id": sid, "usage": {}, "total_cost_usd": 0.01})


def _tools(fake: _Fake) -> dict:
    return AgenteSessoes(run=fake, start=lambda job: job()).tools()


def test_claude_nivel2_e_retomada(tmp_path: Path) -> None:
    fake = _Fake(_claude_json())
    tools = _tools(fake)
    msg = tools["agente_enviar"].handler(
        {"agente": "claude", "mensagem": "rode os testes", "pasta": str(tmp_path)}
    )
    ident = msg.split()[1]
    argv, kwargs = fake.calls[0]
    assert argv[:2] == ["claude", "-p"] and "acceptEdits" in argv and "--resume" not in argv
    assert kwargs["input"] == "rode os testes" and kwargs["shell"] is False
    assert kwargs["cwd"] == tmp_path.resolve()
    assert "Bash(git push:*)" in argv and "Bash(git commit:*)" not in argv
    result = tools["agente_resultado"].handler({})
    assert "feito" in result and "claude --resume sid-1" in result and "não confiável" in result
    tools["agente_enviar"].handler({"sessao": ident, "mensagem": "e agora?"})
    assert fake.calls[1][0][-2:] == ["--resume", "sid-1"]


def test_claude_nivel1_plan_e_nivel3_lista_fechada(tmp_path: Path) -> None:
    fake = _Fake(_claude_json())
    tools = _tools(fake)
    tools["agente_enviar"].handler(
        {"agente": "claude", "mensagem": "a", "pasta": str(tmp_path), "nivel": 1}
    )
    tools["agente_enviar"].handler(
        {"agente": "claude", "mensagem": "b", "pasta": str(tmp_path), "nivel": 3}
    )
    assert "plan" in fake.calls[0][0]
    assert "Bash(git commit:*)" in fake.calls[1][0]


def test_codex_novo_e_retomado(tmp_path: Path) -> None:
    fake = _Fake('{"type":"thread.started","thread_id":"t-9"}\n', escrever="pronto")
    tools = _tools(fake)
    msg = tools["agente_enviar"].handler(
        {"agente": "codex", "mensagem": "x", "pasta": str(tmp_path)}
    )
    argv = fake.calls[0][0]
    assert argv[:2] == ["codex", "exec"] and argv[argv.index("-s") + 1] == "workspace-write"
    assert argv[-1] == "-"
    assert "pronto" in tools["agente_resultado"].handler({"sessao": msg.split()[1]})
    tools["agente_enviar"].handler({"sessao": msg.split()[1], "mensagem": "y"})
    assert fake.calls[1][0][:3] == ["codex", "exec", "resume"] and "t-9" in fake.calls[1][0]


def test_agy_indisponivel_e_agente_invalido(tmp_path: Path) -> None:
    tools = _tools(_Fake())
    assert (
        tools["agente_enviar"].handler({"agente": "agy", "mensagem": "a", "pasta": str(tmp_path)})
        == AGY_OFF
    )
    assert (
        tools["agente_enviar"]
        .handler({"agente": "gpt", "mensagem": "a", "pasta": str(tmp_path)})
        .startswith("Recusado")
    )


@pytest.mark.parametrize("pasta", ["C:/", "C:/dev", "C:/Users/fulano", "C:/Windows", "relativa"])
def test_pasta_ampla_ou_proibida(pasta: str) -> None:
    result = _tools(_Fake())["agente_enviar"].handler(
        {"agente": "claude", "mensagem": "a", "pasta": pasta}
    )
    assert result.startswith("Recusado")


def test_rodando_desconhecida_e_erro(tmp_path: Path) -> None:
    sessoes = AgenteSessoes(run=_Fake("não é json"), start=lambda job: None)
    tools = sessoes.tools()
    assert tools["agente_resultado"].handler({}) == "Nenhuma sessão de agente aberta."
    msg = tools["agente_enviar"].handler(
        {"agente": "claude", "mensagem": "a", "pasta": str(tmp_path)}
    )
    ident = msg.split()[1]
    assert "ainda trabalhando" in tools["agente_resultado"].handler({"sessao": ident})
    assert "ainda está trabalhando" in tools["agente_enviar"].handler(
        {"sessao": ident, "mensagem": "b"}
    )
    assert "desconhecida" in tools["agente_resultado"].handler({"sessao": "zzz"})
    falha = _tools(_Fake("não é json"))
    falha["agente_enviar"].handler({"agente": "claude", "mensagem": "a", "pasta": str(tmp_path)})
    assert "falhou" in falha["agente_resultado"].handler({})


def test_cartao_so_no_envio() -> None:
    assert is_write_tool("agente_enviar")
    assert not is_write_tool("agente_resultado") and not is_write_tool("agente_listar")


def test_prompts_mandam_usar_agente_enviar_e_nao_inventar_envio() -> None:
    """Regressão de 12/11: o Gemma disse 'enviado ao Claude' sem chamar ferramenta."""
    from central_ia.code_mode import CODE_MODE_SYSTEM_PROMPT, HYBRID_SYSTEM_PROMPT

    for prompt in (HYBRID_SYSTEM_PROMPT, CODE_MODE_SYSTEM_PROMPT):
        assert "agente_enviar" in prompt and "agente_resultado" in prompt
        assert "comandos interativos" in prompt
        assert "/remote-control" not in prompt  # o Gemma repetia o exemplo fora de contexto
