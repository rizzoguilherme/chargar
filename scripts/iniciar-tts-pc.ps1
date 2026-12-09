# Inicia o servidor de voz local (TTS: SAPI pt-BR + Opus) para as respostas em áudio do Chargar.
# O IP da Tailscale do PC vem de .env\hosts-tailscale.txt (linha IP-PC=...), fora do git.
# Usado pela tarefa agendada "Central IA - TTS do PC"; porta 8083, sem nuvem.
$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
Set-Location $repo

$linha = Get-Content (Join-Path $repo '.env\hosts-tailscale.txt') | Where-Object { $_ -match '^IP-PC=' }
if (-not $linha) { throw 'IP-PC ausente em .env\hosts-tailscale.txt' }

$env:TTS_HOST = ($linha -split '=', 2)[1].Trim()
$env:TTS_PORT = '8083'
$env:TTS_TOKEN_FILE = Join-Path (Join-Path $HOME '.oci') 'keys\tts.key'

# O venv do projeto não tem o PyAV (fica no Python global): tira o venv do PATH da tarefa.
$env:PATH = ($env:PATH -split ';' | Where-Object { $_ -notlike '*.venv*' }) -join ';'

$varDir = Join-Path $repo 'var'
New-Item -ItemType Directory -Force -Path $varDir | Out-Null
$py = (Get-Command python -ErrorAction Stop).Source
$pyw = Join-Path (Split-Path $py) 'pythonw.exe'
if (-not (Test-Path $pyw)) { $pyw = $py }
Start-Process -WindowStyle Hidden -FilePath $pyw -ArgumentList '-m', 'central_ia.tts_server' `
    -WorkingDirectory $repo `
    -RedirectStandardOutput (Join-Path $varDir 'tts-pc.out') `
    -RedirectStandardError (Join-Path $varDir 'tts-pc.log')
