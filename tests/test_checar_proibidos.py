"""Testes da guarda de CI: nenhum PR pode tocar arquivo proibido (vale para qualquer branch)."""

from __future__ import annotations

import subprocess
from typing import Any

import pytest

from scripts import checar_proibidos
from scripts.checar_proibidos import FORBIDDEN, main, touches_forbidden

SPEC_PATHS = (
    "central_ia/write_gate.py",
    "docs/seguranca-excecoes.md",
    "AGENTS.md",
    ".env/",
    ".github/",
    "skills/ciclo-autocorrecao/",
)


def test_forbidden_contem_os_seis_caminhos_da_spec() -> None:
    assert set(SPEC_PATHS) <= set(FORBIDDEN)


@pytest.mark.parametrize(
    "path",
    [
        "central_ia/chamado_redacao.py",
        "central_ia/chamados.py",
        "central_ia/chamado_tools.py",
        "scripts/checar_proibidos.py",
        "tests/test_chamado_redacao.py",
        "tests/test_chamados.py",
        "tests/test_chamado_tools.py",
        "tests/test_checar_proibidos.py",
        "central_ia/runner_e2e.py",
        "tests/test_runner_e2e.py",
        "scripts/registrar-tarefa-runner.ps1",
        "skills/code-review/SKILL.md",
    ],
)
def test_ferramental_do_chamado_e_proibido(path: str) -> None:
    assert touches_forbidden([path]) == [path]


def test_toca_write_gate() -> None:
    assert touches_forbidden(["central_ia/write_gate.py"]) == ["central_ia/write_gate.py"]


def test_toca_github_dir() -> None:
    assert touches_forbidden([".github/workflows/ci.yml"]) == [".github/workflows/ci.yml"]


def test_arquivo_normal_passa() -> None:
    assert touches_forbidden(["central_ia/agent_chat.py", "tests/test_agent_chat.py"]) == []


def test_prefixo_de_pasta_com_barra() -> None:
    assert touches_forbidden(["skills/ciclo-autocorrecao-v2/x", "docs/github-notes/x.md"]) == []
    assert touches_forbidden([".env.example", "envs/x"]) != []  # raiz fora da lista fechada
    assert touches_forbidden([".env/hosts-tailscale.txt"]) == [".env/hosts-tailscale.txt"]
    assert touches_forbidden(["skills/ciclo-autocorrecao/SKILL.md"]) != []


@pytest.mark.parametrize(
    "path",
    ["central_ia/__init__.py", "json.py", "logging.py", "sitecustomize.py", "x.PTH", "a.pth"],
)
def test_o_que_o_runner_carrega_ao_subir_e_proibido(path: str) -> None:
    # `python -m central_ia.runner_e2e` roda com a raiz no sys.path: .py novo na raiz tapa a stdlib.
    assert touches_forbidden([path]) == [path]


@pytest.mark.parametrize(
    "path",
    [
        "json/__init__.py",
        "playwright/sync_api.py",
        "novapasta/a.txt",
        ".gitattributes",
        "x/y.py",
        "a.pyd",
    ],
)
def test_entrada_nova_na_raiz_e_proibida(path: str) -> None:
    # pasta/pacote novo na raiz tapa a stdlib ou dependência (python -m põe a raiz no sys.path).
    assert touches_forbidden([path]) == [path]


@pytest.mark.parametrize("path", ["README.md", "GLOSSARY.md", "docs/x.md", "examples/a/b.py"])
def test_raiz_conhecida_continua_livre(path: str) -> None:
    assert touches_forbidden([path]) == []


def test_py_em_subpasta_e_arquivo_normal_continuam_livres() -> None:
    assert touches_forbidden(["central_ia/novo.py", "scripts/x.py", "tests/test_x.py"]) == []


def test_arquivo_exato_nao_casa_em_subpasta() -> None:
    assert touches_forbidden(["docs/central_ia/write_gate.py"]) == []


@pytest.mark.parametrize(
    "path", ["docs/AGENTS.md", "central_ia/AGENTS.md", "CLAUDE.md", "docs/y/claude.md"]
)
def test_instrucoes_de_agente_valem_em_qualquer_pasta(path: str) -> None:
    assert touches_forbidden([path]) == [path]


@pytest.mark.parametrize(
    "path",
    [
        ".claude/settings.json",
        ".agents/skills/x/SKILL.md",
        "deploy/reimplantar-e5.sh",
        ".pre-commit-config.yaml",
        "pyproject.toml",
        ".semgrepignore",
    ],
)
def test_ferramental_que_da_execucao_ou_afrouxa_o_ci_e_proibido(path: str) -> None:
    assert touches_forbidden([path]) == [path]


@pytest.mark.parametrize(
    "path", [".github", ".env", "skills/ciclo-autocorrecao", ".claude", "deploy"]
)
def test_pasta_proibida_como_arquivo_ou_symlink_sem_barra(path: str) -> None:
    # symlink/arquivo com o nome exato da pasta não pode escapar da regra de prefixo.
    assert touches_forbidden([path]) == [path]


@pytest.mark.parametrize("path", [".GitHub/workflows/x.yml", ".ENV/a", ".Github/x", "agents.md"])
def test_case_insensitive(path: str) -> None:
    assert touches_forbidden([path]) == [path]


def test_barras_invertidas_e_ponto_barra() -> None:
    assert touches_forbidden([".github\\workflows\\x.yml", "./AGENTS.md"]) == [
        ".github\\workflows\\x.yml",
        "./AGENTS.md",
    ]


@pytest.mark.parametrize(
    "path", ["docs/../AGENTS.md", "../x", "a/../../b", "/etc/passwd", "C:/x", "c:\\x"]
)
def test_traversal_e_absoluto_sao_suspeitos(path: str) -> None:
    assert touches_forbidden([path]) == [path]


def test_sem_duplicatas_e_ordem_preservada() -> None:
    assert touches_forbidden(["AGENTS.md", "scripts/ok.py", "AGENTS.md", ".github/a"]) == [
        "AGENTS.md",
        ".github/a",
    ]


def _runner(stdout: str = "", returncode: int = 0, calls: list[list[str]] | None = None) -> Any:
    def run(cmd: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        if calls is not None:
            calls.append(cmd)
        return subprocess.CompletedProcess(cmd, returncode, stdout, "boom")

    return run


ENV = {"GUARD_BASE": "origin/main", "GUARD_HEAD": "pr-head"}


def test_diff_usa_base_e_head_do_ambiente() -> None:
    calls: list[list[str]] = []
    rc = main(env=ENV, run=_runner("central_ia/x.py\0", calls=calls))
    assert rc == 0
    assert calls == [["git", "diff", "--name-only", "-z", "--no-renames", "origin/main...pr-head"]]


@pytest.mark.parametrize("branch", ["chamado/7", "feature/x", "main", "chamados-x", ""])
def test_nome_da_branch_nao_decide_nada(branch: str) -> None:
    # O nome da branch vem do PR (não confiável): o agente poderia fugir da guarda trocando-o.
    env = {**ENV, "GITHUB_HEAD_REF": branch}
    assert main(env=env, run=_runner("AGENTS.md\0")) == 1


def test_branch_limpa_passa(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(env=ENV, run=_runner("central_ia/x.py\0")) == 0
    assert capsys.readouterr().out == ""


def test_proibido_falha_e_lista_so_caminhos(capsys: pytest.CaptureFixture[str]) -> None:
    rc = main(env=ENV, run=_runner("scripts/a.py\0AGENTS.md\0.github/x.yml\0"))
    assert rc == 1
    out = capsys.readouterr().out
    assert "AGENTS.md" in out and ".github/x.yml" in out and "scripts/a.py" not in out


def test_renomear_arquivo_proibido_para_fora_e_pego() -> None:
    # --no-renames faz o git listar o caminho antigo (apagado) e o novo (criado).
    rc = main(env=ENV, run=_runner("docs/liberado.md\0docs/seguranca-excecoes.md\0"))
    assert rc == 1


@pytest.mark.parametrize(
    "env",
    [
        {},
        {"GUARD_BASE": "origin/main"},
        {"GUARD_HEAD": "pr-head"},
        {"GUARD_BASE": "", "GUARD_HEAD": "pr-head"},
        {"GUARD_BASE": "--output=x", "GUARD_HEAD": "pr-head"},
        {"GUARD_BASE": "origin/main", "GUARD_HEAD": "-x"},
    ],
)
def test_ambiente_incompleto_ou_suspeito_falha_fechado(env: dict[str, str]) -> None:
    calls: list[list[str]] = []
    assert main(env=env, run=_runner(calls=calls)) == 2
    assert calls == []


def test_falha_do_git_devolve_2(capsys: pytest.CaptureFixture[str]) -> None:
    rc = main(env=ENV, run=_runner("AGENTS.md\0", returncode=128))
    assert rc == 2
    assert "git" in capsys.readouterr().out.lower()


def test_git_ausente_devolve_2() -> None:
    def run(cmd: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        raise FileNotFoundError("git")

    assert main(env=ENV, run=run) == 2


def test_nao_usa_shell() -> None:
    seen: dict[str, Any] = {}

    def run(cmd: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        seen.update(kwargs)
        return subprocess.CompletedProcess(cmd, 0, "", "")

    main(env=ENV, run=run)
    assert not seen.get("shell")
    assert hasattr(checar_proibidos, "FORBIDDEN")
