"""Executa o roteiro de implantação com ssh/scp falsos, sem rede nem reinício."""

import os
import subprocess
from pathlib import Path

import pytest

from tests.test_e2_ops import _BASH


def test_deploy_includes_window_runtime_and_pages():
    """A lista fixa deve levar todos os arquivos necessários ao canal da janela."""
    root = Path(__file__).resolve().parents[1]
    deploy = (root / "deploy/reimplantar-e5.sh").read_text(encoding="utf-8")
    for name in ("avatar_ws.py", "avatar_client.html", "janela_client.html", "janela_canal.py"):
        assert f"central_ia/{name}" in deploy
        assert (root / "central_ia" / name).is_file()


@pytest.mark.skipif(not _BASH, reason="bash indisponível")
def test_deploy_copies_assets_before_installing_service(tmp_path):
    """O GIF deve ser transferido para o repositório remoto antes de reiniciar o bot."""
    env_dir = tmp_path / ".env"
    env_dir.mkdir()
    (env_dir / "hosts-tailscale.txt").write_text("E5 192.0.2.1\n", encoding="utf-8")
    calls = tmp_path / "calls.log"
    script = Path(__file__).resolve().parents[1] / "deploy/reimplantar-e5.sh"
    stubbed = (
        'scp() { printf "SCP" >> "$CALLS"; printf "|%s" "$@" >> "$CALLS"; printf "\\n" >> "$CALLS"; }\n'
        'ssh() { printf "SSH" >> "$CALLS"; printf "|%s" "$@" >> "$CALLS"; printf "\\n" >> "$CALLS"; }\n'
        'source "$DEPLOY_SCRIPT"\n'
    )
    result = subprocess.run(  # noqa: S603 -- somente funções locais substituem ssh e scp
        [_BASH, "-c", stubbed],
        cwd=tmp_path,
        env={**os.environ, "CALLS": calls.as_posix(), "DEPLOY_SCRIPT": script.as_posix()},
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    records = calls.read_text(encoding="utf-8").splitlines()
    asset_copy = next(
        (line for line in records if line.startswith("SCP|") and "|assets/|" in line), None
    )
    assert asset_copy is not None, "o roteiro não copia o diretório assets/"
    assert "|-r|" in asset_copy
    assert asset_copy.endswith(":/home/ubuntu/central-ia/")
    unit_copy = next(line for line in records if "|deploy/central-ia-chargar.service|" in line)
    service_update = next(line for line in records if line.startswith("SSH|"))
    assert records.index(asset_copy) < records.index(unit_copy) < records.index(service_update)
