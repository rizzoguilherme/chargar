"""Preparação local somente em pastas temporárias, sem Claude ou Maestri reais."""

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/preparar-sessao-wire.ps1"
POWERSHELL = shutil.which("pwsh") or shutil.which("powershell")
pytestmark = pytest.mark.skipif(not POWERSHELL, reason="PowerShell indisponível")


def run(folder, script=SCRIPT):
    return subprocess.run(  # noqa: S603 -- script versionado, destino temporário explícito
        [POWERSHELL, "-NoProfile", "-NonInteractive", "-File", str(script), "-Pasta", str(folder)],
        capture_output=True,
        timeout=20,
        check=False,
    )


def test_creates_only_scoped_files_and_is_idempotent(tmp_path):
    folder = tmp_path / "sessao"
    assert run(folder).returncode == 0
    settings = folder / ".claude/settings.json"
    config = json.loads(settings.read_text(encoding="utf-8-sig"))
    permissions = config["permissions"]
    assert permissions["defaultMode"] == "acceptEdits"
    assert permissions["blockWritesOutsideWorkingDirectories"] is True
    assert permissions["blockReadsOutsideWorkingDirectories"] is True
    assert permissions["disableBypassPermissionsMode"] == "disable"
    assert permissions["allow"] == [
        "Read(/**)",
        "Glob",
        "Grep",
        "Bash(maestri say 'Sessao pronta.')",
        "Bash(maestri check 'Sessao Chargar')",
    ]
    assert {
        "WebFetch",
        "WebSearch",
        "PowerShell",
        "Bash(rm:*)",
        "Bash(curl:*)",
        "Bash(powershell:*)",
        "Bash(pwsh:*)",
        "Bash(pip:*)",
        "Bash(npm:*)",
        "Bash(git push:*)",
        "Bash(maestri ask:*)",
        "Bash(mv:*)",
        "Bash(cp:*)",
        "Bash(sed:*)",
        "Edit(/AGENTS.md)",
        "Edit(/CLAUDE.md)",
        "Edit(/.claude/**)",
    } <= set(permissions["deny"])
    assert config["hooks"]["PreToolUse"][0]["matcher"] == "Bash"
    assert config["hooks"]["PreToolUse"][0]["hooks"][0]["onFailure"] == "block"
    assert config["hooks"]["PreToolUse"][0]["hooks"][0]["shell"] == "powershell"
    guard = folder / ".claude/wire-sessao-guard.ps1"
    assert str(guard) in config["hooks"]["PreToolUse"][0]["hooks"][0]["command"]
    if os.name == "nt":
        import stat

        for path in (settings, guard, folder / "AGENTS.md", folder / "CLAUDE.md"):
            assert path.stat().st_file_attributes & stat.FILE_ATTRIBUTE_READONLY
            with pytest.raises(PermissionError):
                path.write_text("nao alterar", encoding="utf-8")
    agents = (folder / "AGENTS.md").read_text(encoding="utf-8-sig")
    assert "fora desta pasta" in agents and "esperar o dono" in agents
    assert "Sem rede" in agents and "acceptEdits" in agents
    assert (folder / "CLAUDE.md").read_text(encoding="utf-8-sig").strip() == "@AGENTS.md"
    before = {
        p.relative_to(folder): (p.read_bytes(), p.stat().st_mtime_ns)
        for p in folder.rglob("*")
        if p.is_file()
    }
    assert run(folder).returncode == 0
    assert before == {
        p.relative_to(folder): (p.read_bytes(), p.stat().st_mtime_ns)
        for p in folder.rglob("*")
        if p.is_file()
    }
    assert set(tmp_path.iterdir()) == {folder}


def test_existing_settings_are_backed_up_and_preserved(tmp_path):
    folder = tmp_path / "sessao"
    config_dir = folder / ".claude"
    config_dir.mkdir(parents=True)
    settings = config_dir / "settings.json"
    original = b'{"permissions":{"allow":["Read"]}}\n'
    settings.write_bytes(original)
    assert run(folder).returncode != 0
    assert settings.read_bytes() == original
    backups = list(config_dir.glob("settings.json.*.bak"))
    assert len(backups) == 1 and backups[0].read_bytes() == original
    assert run(folder).returncode != 0
    assert list(config_dir.glob("settings.json.*.bak")) == backups
    assert not (folder / "AGENTS.md").exists()


@pytest.mark.parametrize("marker", [".git", ".claude/settings.local.json"])
def test_existing_repository_or_local_overrides_are_refused(tmp_path, marker):
    folder = tmp_path / "sessao"
    marked = folder / marker
    marked.parent.mkdir(parents=True, exist_ok=True)
    marked.write_text("preserve", encoding="utf-8")
    assert run(folder).returncode != 0
    assert marked.read_text(encoding="utf-8") == "preserve"
    assert not (folder / ".claude/settings.json").exists()


@pytest.mark.parametrize("name", ["AGENTS.md", "CLAUDE.md"])
def test_existing_instructions_are_preserved_without_partial_setup(tmp_path, name):
    folder = tmp_path / "sessao"
    folder.mkdir()
    original = folder / name
    original.write_text("instrucoes do dono", encoding="utf-8")
    assert run(folder).returncode != 0
    assert original.read_text(encoding="utf-8") == "instrucoes do dono"
    assert len(list(folder.glob(name + ".*.bak"))) == 1
    assert not (folder / ".claude/settings.json").exists()


def test_repository_ancestor_is_refused(tmp_path):
    repo = tmp_path / "repo"
    (repo / ".git").mkdir(parents=True)
    folder = repo / "nested" / "sessao"
    assert run(folder).returncode != 0
    assert not folder.exists()


def test_directory_link_cannot_redirect_configuration(tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    folder = tmp_path / "sessao"
    folder.mkdir()
    try:
        (folder / ".claude").symlink_to(outside, target_is_directory=True)
    except OSError:
        pytest.skip("symlink indisponível sem privilégio")
    assert run(folder).returncode != 0
    assert not list(outside.iterdir())


@pytest.mark.skipif(os.name != "nt", reason="validação de caminhos Windows")
@pytest.mark.parametrize(
    "path", ["C:/", "C:/dev", os.path.expanduser("~"), "//srv/share", r"\\srv\share"]
)
def test_unsafe_path_is_refused_before_any_filesystem_access(tmp_path, path):
    # Para antes de tocar o caminho real, mesmo se a validação regredir.
    source = SCRIPT.read_text(encoding="utf-8")
    marker = "\nAssert-LocalPath $destino\n"
    assert source.count(marker) == 1
    script = tmp_path / "validation.ps1"
    script.write_text(source.replace(marker, "\nexit 99\n", 1), encoding="utf-8")
    result = run(path, script)
    assert result.returncode not in {0, 99}
    assert b"Use uma pasta" in result.stderr


@pytest.fixture
def guard(tmp_path):
    folder = tmp_path / "sessao"
    assert run(folder).returncode == 0
    return folder / ".claude/wire-sessao-guard.ps1"


@pytest.mark.parametrize(
    "command,accepted",
    [
        ("maestri say 'Sessao pronta.'", True),
        ("maestri check 'Sessao Chargar'", True),
        ("maestri check Regente", False),
        ("maestri check 'Regente'", False),
        ("maestri say --attach C:/fora/arquivo texto", False),
        ("maestri say --file=C:/fora/arquivo", False),
        ("maestri say '![imagem](C:/fora/arquivo.png)'", False),
        ("maestri ask Regente texto", False),
        ("maestri check 'Sessao Chargar'; maestri check Regente", False),
        ("maestri check $terminal", False),
        ("mv AGENTS.md outro.md", False),
        ("cp outro.md CLAUDE.md", False),
        ("sed -i s/a/b/ AGENTS.md", False),
    ],
)
def test_guard_only_accepts_two_literal_commands(guard, command, accepted):
    result = subprocess.run(  # noqa: S603 -- apenas hook local, nunca executa o comando recebido
        [POWERSHELL, "-NoProfile", "-NonInteractive", "-File", str(guard)],
        input=json.dumps({"tool_name": "Bash", "tool_input": {"command": command}}).encode(),
        capture_output=True,
        timeout=20,
        check=False,
    )
    assert result.returncode == (0 if accepted else 2)


def test_configured_hook_handles_literal_path_without_shell_expansion(tmp_path):
    folder = tmp_path / "sessao $() com 'aspas'"
    assert run(folder).returncode == 0
    config = json.loads((folder / ".claude/settings.json").read_text(encoding="utf-8-sig"))
    command = config["hooks"]["PreToolUse"][0]["hooks"][0]["command"]
    result = subprocess.run(  # noqa: S603 -- comando gerado do hook, sem executar Maestri
        [POWERSHELL, "-NoProfile", "-NonInteractive", "-Command", command],
        input=json.dumps(
            {"tool_name": "Bash", "tool_input": {"command": "maestri say 'Sessao pronta.'"}}
        ).encode(),
        capture_output=True,
        timeout=20,
        check=False,
    )
    assert result.returncode == 0, result.stderr


def test_guard_invalid_json_is_blocked_without_echoing_input(guard):
    result = subprocess.run(  # noqa: S603 -- hook local com entrada inválida sintética
        [POWERSHELL, "-NoProfile", "-NonInteractive", "-File", str(guard)],
        input=b"segredo-sintetico-sem-json",
        capture_output=True,
        timeout=20,
        check=False,
    )
    assert result.returncode == 2
    assert b"segredo-sintetico" not in result.stderr + result.stdout


def test_guard_malformed_tool_name_is_blocked(guard):
    result = subprocess.run(  # noqa: S603 -- hook local, nenhuma ferramenta é executada
        [POWERSHELL, "-NoProfile", "-NonInteractive", "-File", str(guard)],
        input=json.dumps(
            {"tool_name": ["Bash"], "tool_input": {"command": "maestri say 'Sessao pronta.'"}}
        ).encode(),
        capture_output=True,
        timeout=20,
        check=False,
    )
    assert result.returncode == 2
