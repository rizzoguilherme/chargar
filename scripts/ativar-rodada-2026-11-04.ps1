# Ativa a rodada de 04/11/2026 no PC: dependência do /video, reinício da Ponte (8082) e do MCP (8700).
# Rode UMA vez num PowerShell como administrador:  powershell -ExecutionPolicy Bypass -File C:\dev\central-ia\scripts\ativar-rodada-2026-11-04.ps1
# Não imprime segredos. Cada passo diz se deu certo; o script para no primeiro erro.
$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
Set-Location $repo

$admin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $admin) { throw 'Abra o PowerShell como administrador.' }

function Reiniciar-Tarefa([string]$nome, [int]$porta) {
    Stop-ScheduledTask -TaskName $nome -ErrorAction SilentlyContinue
    # Stop-ScheduledTask não mata o Python filho: encerra quem escuta a porta.
    Get-NetTCPConnection -LocalPort $porta -State Listen -ErrorAction SilentlyContinue |
        ForEach-Object { taskkill /PID $_.OwningProcess /T /F | Out-Null }
    Start-ScheduledTask -TaskName $nome
    Start-Sleep 6
    $ok = Get-NetTCPConnection -LocalPort $porta -State Listen -ErrorAction SilentlyContinue
    if (-not $ok) { throw "$nome não está escutando na porta $porta; veja var\ponte-pc.log ou var\mcp-pc.log" }
    Write-Host "OK: $nome escutando na porta $porta"
}

Write-Host '1/3 yt-dlp (versão fixada) no .venv'
& "$repo\.venv\Scripts\python.exe" -m pip install --disable-pip-version-check -r "$repo\requirements-video.txt"
if ($LASTEXITCODE -ne 0) { throw 'pip falhou' }

Write-Host '2/3 Ponte do PC (/claude, /uso, /video, sessões)'
Reiniciar-Tarefa 'Central IA - Ponte do PC' 8082

Write-Host '3/3 MCP do PC (notion_atualizar_titulo)'
Reiniciar-Tarefa 'Central IA - MCP do PC' 8700

Write-Host 'Pronto. Wire do Maestri segue desligado até você configurar (ver docs/handoffs/HANDOFF-f3-wire.md).'
