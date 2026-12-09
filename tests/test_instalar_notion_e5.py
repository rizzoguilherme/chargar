"""Instalador Notion executado só em diretório temporário, com ssh/scp falsos."""

import json
import os
import secrets
import shutil
import subprocess
from pathlib import Path

import pytest

from tests.test_e2_ops import _BASH

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/instalar-notion-e5.sh"
pytestmark = pytest.mark.skipif(not _BASH, reason="bash indisponível")

STUBS = r"""
python3() { python "$@"; }
scp() { printf 'SCP|%s\n' "$*" >> "$CALLS"; return "${FAIL_SCP:-0}"; }
sudo() { printf 'SUDO|%s\n' "$*" >> "$CALLS"; }
systemctl() { printf 'SYSTEMCTL|%s\n' "$*" >> "$CALLS"; echo active; }
sleep() { :; }
ssh() {
    printf 'SSH|%s\n' "$*" >> "$CALLS"
    local command="${@: -1}"
    command="${command//\/home\/ubuntu\/central-ia/$REMOTE_ROOT}"
    if [[ "$command" == 'bash -s' ]]; then
        local body
        body=$(cat)
        body="${body//\/home\/ubuntu\/central-ia/$REMOTE_ROOT}"
        bash -c "$body"
    elif [[ "$command" == python3* ]]; then
        bash -c "$command"
    fi
}
export -f python3 scp sudo systemctl sleep ssh
source "$INSTALLER"
"""


@pytest.fixture
def install(tmp_path):
    local = tmp_path / "pc"
    local.mkdir()
    (local / "deploy").mkdir()
    for name in ("reimplantar-e5.sh", "central-ia-mcp-notion.service"):
        shutil.copyfile(SCRIPT.parents[1] / "deploy" / name, local / "deploy" / name)
    env_dir = local / ".env"
    env_dir.mkdir()
    (env_dir / "hosts-tailscale.txt").write_text("E5 192.0.2.1\n", encoding="utf-8")
    remote = tmp_path / "remote"
    (remote / ".env").mkdir(parents=True)
    config = remote / ".env/mcp-servers.json"
    config.write_text('[{"name":"casa","description":"Notion antigo","extra":true}]\n')
    package = remote / "central_ia"
    package.mkdir()
    (package / "__init__.py").touch()
    (package / "mcp_client.py").write_text(
        "from pathlib import Path\n"
        "class McpError(Exception): pass\n"
        "def read_token_file(path): return Path(path).read_text().strip()\n"
        "class McpServer:\n"
        "    def __init__(self, **kwargs): pass\n"
        "class McpHttpClient:\n"
        "    def __init__(self, *args, **kwargs): pass\n"
        "    def list_tools(self):\n"
        '        return [{"name": "notion_" + name} for name in '
        '["buscar", "ler_pagina", "criar_pagina", "atualizar_titulo", '
        '"arquivar_pagina", "anexar_texto"]]\n',
        encoding="utf-8",
    )
    calls = tmp_path / "calls.log"
    token = secrets.token_urlsafe(32)
    parent = secrets.token_hex(16)

    def run(*, input_text=None, **extra):
        result = subprocess.run(  # noqa: S603 -- bash com funções locais, nenhuma rede
            [_BASH, "-x", "-c", STUBS],
            cwd=local,
            env={
                **os.environ,
                "INSTALLER": SCRIPT.as_posix(),
                "REMOTE_ROOT": remote.as_posix(),
                "CALLS": calls.as_posix(),
                "PYTHONIOENCODING": "utf-8",
                **extra,
            },
            input=(input_text if input_text is not None else f"{token}\n{parent}\n").encode(),
            capture_output=True,
            timeout=30,
            check=False,
        )
        result.stdout = result.stdout.decode("utf-8")
        result.stderr = result.stderr.decode("utf-8")
        log = calls.read_text() if calls.exists() else ""
        assert token not in result.stdout + result.stderr + log
        assert parent not in result.stdout + result.stderr + log
        return result, log

    return run, remote, config, token, parent


def test_instala_e_repete_sem_duplicar_nem_rotacionar_chave(install):
    run, remote, config, token, parent = install
    before = config.read_bytes()
    result, log = run()
    assert result.returncode == 0, result.stderr
    assert (remote / ".env/notion.key").read_text().strip() == token
    assert (remote / ".env/notion.env").read_text().strip() == f"NOTION_DEFAULT_PARENT_ID={parent}"
    key = (remote / ".env/mcp_notion.key").read_bytes()
    entries = json.loads(config.read_text())
    assert entries[0]["extra"] is True
    assert "Notion" not in entries[0]["description"]
    assert entries[1]["name"] == "notion"
    assert entries[1]["url"] == "http://127.0.0.1:8706/mcp"
    assert next(config.parent.glob("mcp-servers.json.bak-*")).read_bytes() == before
    assert "IdentitiesOnly=yes" in log and "oracle_vm_central_ia.key" in log
    assert "enable --now central-ia-mcp-notion" in log
    assert "restart central-ia-mcp-notion" in log
    assert "restart central-ia-chargar" in log
    assert "is-active central-ia-mcp-notion" in log
    assert "6 ferramentas" in result.stdout
    assert "Central IA - MCP do PC" in result.stdout
    assert "CONFIRMO ESCRITA" in result.stdout
    config_before = config.read_bytes()
    result, _ = run()
    assert result.returncode == 0, result.stderr
    assert config.read_bytes() == config_before
    assert len(list(config.parent.glob("mcp-servers.json.bak-*"))) == 1
    assert (remote / ".env/mcp_notion.key").read_bytes() == key
    if os.name != "nt":
        for name in ("notion.key", "notion.env", "mcp_notion.key"):
            assert (remote / ".env" / name).stat().st_mode & 0o777 == 0o600


@pytest.mark.parametrize("input_text", ["\n\n", "invalid\n$(touch injected)\n"])
def test_entrada_invalida_nao_chama_rede(install, input_text):
    run, _, _, _, _ = install
    result, log = run(input_text=input_text)
    assert result.returncode != 0
    assert not log


def test_falha_na_copia_interrompe_antes_de_gravar_segredos(install):
    run, remote, _, _, _ = install
    result, log = run(FAIL_SCP="1")
    assert result.returncode != 0
    assert "SSH|" not in log
    assert not (remote / ".env/notion.key").exists()


def test_json_invalido_preservado_sem_reiniciar_servicos(install):
    run, _, config, _, _ = install
    config.write_text("invalid json")
    result, log = run()
    assert result.returncode != 0
    assert config.read_text() == "invalid json"
    assert "SUDO|" not in log


def test_entrada_notion_existente_e_preservada(install):
    run, _, config, _, _ = install
    original = '[{"name":"notion","url":"http://127.0.0.1:8706/mcp","extra":42}]\n'
    config.write_text(original)
    result, _ = run()
    assert result.returncode == 0, result.stderr
    assert config.read_text() == original
    assert not list(config.parent.glob("mcp-servers.json.bak-*"))
