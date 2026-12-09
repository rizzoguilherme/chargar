"""Exercita o atalho com hosts e COM sintéticos, sem alterar o Desktop."""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

_POWERSHELL = shutil.which("powershell")


@pytest.mark.skipif(not _POWERSHELL, reason="PowerShell indisponível")
@pytest.mark.parametrize("host", ["E5 100.64.0.5", "E5 999.64.0.5", "PC 100.64.0.5"])
def test_window_shortcut_uses_e5_and_validates_address(host):
    """Só um IPv4 válido da linha E5 produz o atalho sem chave nos argumentos."""
    script = Path(__file__).resolve().parents[1] / "scripts/criar-atalho-janela.ps1"
    command = r"""
$ErrorActionPreference = 'Stop'
function Get-Content { param($LiteralPath) $env:TEST_WINDOW_HOST }
function Test-Path { param($LiteralPath) $true }
$global:shortcutTest = [pscustomobject]@{ TargetPath = ''; Arguments = ''; Description = '' }
$global:shortcutTest | Add-Member -MemberType ScriptMethod -Name Save -Value { }
function New-Object {
    param($ComObject)
    $shellTest = [pscustomobject]@{}
    $shellTest | Add-Member -MemberType ScriptMethod -Name CreateShortcut -Value {
        param($path)
        $global:shortcutTest
    }
    $shellTest
}
try {
    . $env:TEST_WINDOW_SCRIPT
    if ($env:TEST_WINDOW_HOST -ne 'E5 100.64.0.5') { throw 'IP inválido aceito' }
    if ($global:shortcutTest.Arguments -ne '--app=http://100.64.0.5:8765/ --window-size=420,720') {
        throw 'Argumentos incorretos'
    }
    if ($global:shortcutTest.TargetPath -notlike '*msedge.exe') { throw 'Edge ausente' }
} catch {
    if ($env:TEST_WINDOW_HOST -eq 'E5 100.64.0.5' -or $_ -notlike '*IP da e5 ausente*') {
        throw
    }
}
exit 0
"""
    result = subprocess.run(  # noqa: S603 -- script local com COM e entrada substituídos
        [_POWERSHELL, "-NoProfile", "-Command", command],
        env={**os.environ, "TEST_WINDOW_HOST": host, "TEST_WINDOW_SCRIPT": str(script)},
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )
    assert result.returncode == 0, result.stderr
