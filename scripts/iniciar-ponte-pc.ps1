# Inicia o servidor HTTP da ponte de agentes (Claude e Codex) no PC do operador.
# O IP da Tailscale do PC vem de .env\hosts-tailscale.txt (linha IP-PC=...), fora do git.
# Usado pela tarefa agendada "Central IA - Ponte do PC"; porta 8082.
$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
Set-Location $repo

$linha = Get-Content (Join-Path $repo '.env\hosts-tailscale.txt') | Where-Object { $_ -match '^IP-PC=' }
if (-not $linha) { throw 'IP-PC ausente em .env\hosts-tailscale.txt' }

$env:BRIDGE_HOST = ($linha -split '=', 2)[1].Trim()
$env:MAESTRI_WIRE_HOST = $env:BRIDGE_HOST
$env:BRIDGE_PORT = '8082'
$env:BRIDGE_TOKEN_FILE = Join-Path $HOME '.oci\keys\bridge.key'
$env:BRIDGE_OUT_DIR = Join-Path $repo 'var\ponte\saida'
# ASR roda na e5 (Whisper), não no PC; IP-E5 vem de .env\hosts-tailscale.txt, fora do git.
$linhaE5 = Get-Content (Join-Path $repo '.env\hosts-tailscale.txt') | Where-Object { $_ -match '^IP-E5=' }
if (-not $linhaE5) { throw 'IP-E5 ausente em .env\hosts-tailscale.txt' }
$env:ASR_HOST = ($linhaE5 -split '=', 2)[1].Trim()
$env:ASR_PORT = '8081'
$env:ASR_TOKEN_FILE = Join-Path $HOME '.oci\keys\asr.key'
$env:VIDEO_VISION_URL = "http://$($env:BRIDGE_HOST):8080"  # o llama-server escuta só no IP da Tailscale
$env:VIDEO_MAX_PER_HOUR = '10'

# Tira o venv do PATH da tarefa para garantir ambiente limpo com executáveis globais (claude, codex, python).
$env:PATH = ($env:PATH -split ';' | Where-Object { $_ -notlike '*.venv*' }) -join ';'

New-Item -ItemType Directory -Force -Path (Join-Path $repo 'var\ponte\saida') | Out-Null
$log = Join-Path $repo 'var\ponte-pc.log'
cmd /c "`"$repo\.venv\Scripts\python.exe`" -m central_ia.agent_bridge >> `"$log`" 2>&1"
