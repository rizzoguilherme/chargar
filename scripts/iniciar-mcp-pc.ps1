# Inicia o servidor MCP do PC (hora, Obsidian, agenda, planilhas) para o Chargar.
# O IP da Tailscale do PC vem de .env\hosts-tailscale.txt (linha IP-PC=...), fora do git.
# Os segredos ficam em ~\.oci\keys. Usado pela tarefa agendada "Central IA - MCP do PC".
$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
Set-Location $repo

$linha = Get-Content (Join-Path $repo '.env\hosts-tailscale.txt') | Where-Object { $_ -match '^IP-PC=' }
if (-not $linha) { throw 'IP-PC ausente em .env\hosts-tailscale.txt' }
$keys = Join-Path $HOME '.oci\keys'

$env:MCP_HOST = ($linha -split '=', 2)[1].Trim()
$env:MCP_PORT = '8700'
$env:MCP_TOKEN_FILE = Join-Path $keys 'mcp_casa.key'
# Notion saiu do PC: roda na e5 (central-ia-mcp-notion). Sem NOTION_TOKEN_FILE aqui o modulo nao carrega.
$env:CALENDAR_ICS_FILE = Join-Path $keys 'agenda_ical.txt'
# Google saiu do PC (10/11): roda na e5 (central-ia-mcp-google). Sem GOOGLE_CALENDAR_TOKEN_FILE e sem
# MCP_WRITE_TOKEN_FILE aqui, o `casa` nao anuncia Google nem escritas.
Remove-Item Env:GOOGLE_CALENDAR_TOKEN_FILE, Env:MCP_WRITE_TOKEN_FILE -ErrorAction SilentlyContinue
# Obsidian saiu do PC (10/11): o cofre vive na e5 (central-ia-mcp-obsidian) e o Syncthing o espelha aqui.
Remove-Item Env:OBSIDIAN_VAULT -ErrorAction SilentlyContinue
$env:PLANILHAS_DIR = 'C:/dev/planilhas-chargar'
$env:DOCUMENTOS_DIR = 'C:/dev/chargar-documentos' # PDF, docx, pptx, txt, md; so leitura
$env:WEB_LER = '1' # sem dominios em .env/navegador-dominios.txt, toda navegacao e recusada
# Agentes do OpenBot que o Chargar pode chamar (pc_agente): nomes em .env/openbot-agentes.txt, um por linha.
# Sem o arquivo, a ferramenta nao e anunciada. Cada agente precisa estar com "Local scripts" ligado no app.
$agentesOpenbot = Join-Path $repo '.env\openbot-agentes.txt'
if (Test-Path -LiteralPath $agentesOpenbot) {
    $env:OPENBOT_AGENTES = ((Get-Content -LiteralPath $agentesOpenbot | Where-Object { $_.Trim() }) -join ',')
}
# Everything por HTTP em loopback: o MCP roda em S4U (sessao 0) e o es.exe nao alcanca a sessao do dono.
$env:EVERYTHING_HTTP_URL = 'http://127.0.0.1:8714'
# Ponte local WhatsApp (WAHA em 127.0.0.1:8089): chave em .env/waha-api-key.txt.
$chaveWaha = Join-Path $repo '.env\waha-api-key.txt'
if (Test-Path -LiteralPath $chaveWaha) {
    $env:WAHA_API_KEY_FILE = $chaveWaha
}

New-Item -ItemType Directory -Force -Path (Join-Path $repo 'var') | Out-Null
# O log do Python sai no canal de erro; o PowerShell o trataria como falha. O `cmd` redireciona direto.
$log = Join-Path $repo 'var\mcp-pc.log'
$pythonMcp = Join-Path $repo '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $pythonMcp -PathType Leaf)) { throw 'Python do projeto ausente; instale o ambiente .venv.' }
cmd /c "`"$pythonMcp`" -m central_ia.mcp_http_server >> `"$log`" 2>&1"
