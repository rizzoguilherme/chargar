# Inicia o servidor de transcrição local (Whisper, CPU) para o áudio do Chargar.
# O IP da Tailscale do PC vem de .env\hosts-tailscale.txt (linha IP-PC=...), fora do git.
# Usado pela tarefa agendada "Central IA - ASR do PC"; porta 8081, sem nuvem.
$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
Set-Location $repo

$linha = Get-Content (Join-Path $repo '.env\hosts-tailscale.txt') | Where-Object { $_ -match '^IP-PC=' }
if (-not $linha) { throw 'IP-PC ausente em .env\hosts-tailscale.txt' }

$env:ASR_HOST = ($linha -split '=', 2)[1].Trim()
$env:ASR_PORT = '8081'
$env:ASR_THREADS = '4'
$env:ASR_TOKEN_FILE = Join-Path $HOME '.oci\keys\asr.key'
$env:HF_HUB_OFFLINE = '1'

# O venv do projeto não tem o faster-whisper (fica no Python global): tira o venv do PATH da tarefa.
$env:PATH = ($env:PATH -split ';' | Where-Object { $_ -notlike '*.venv*' }) -join ';'

New-Item -ItemType Directory -Force -Path (Join-Path $repo 'var') | Out-Null
# O log do Python sai no canal de erro; o `cmd` redireciona direto (como no MCP do PC).
$log = Join-Path $repo 'var\asr-pc.log'
# Python fixo: um Python mais novo no PATH (ex.: 3.15) não tem o faster-whisper e quebra a transcrição.
$py = Join-Path $env:LOCALAPPDATA 'Programs\Python\Python311\python.exe'
cmd /c "`"$py`" -m central_ia.asr_server >> `"$log`" 2>&1"
