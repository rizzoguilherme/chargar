<# Cria o atalho da janela do Chargar no Desktop, sem guardar a chave de acesso. #>
$ErrorActionPreference = 'Stop'

$raizJanela = Split-Path -Parent $PSScriptRoot
$hostsJanela = Join-Path $raizJanela '.env/hosts-tailscale.txt'
$linhaJanela = Get-Content -LiteralPath $hostsJanela | Where-Object { $_ -match '(?i)\bE5\b' } | Select-Object -First 1
if (-not $linhaJanela) { throw 'IP da e5 ausente em .env/hosts-tailscale.txt.' }
$ipJanela = [regex]::Match([string]$linhaJanela, '\b\d{1,3}(?:\.\d{1,3}){3}\b').Value
$enderecoJanela = $null
if (-not [System.Net.IPAddress]::TryParse($ipJanela, [ref]$enderecoJanela)) {
    throw 'IP da e5 ausente ou inválido em .env/hosts-tailscale.txt.'
}

$edgeJanela = @(
    "${env:ProgramFiles(x86)}\Microsoft\Edge\Application\msedge.exe"
    "$env:ProgramFiles\Microsoft\Edge\Application\msedge.exe"
    "$env:LOCALAPPDATA\Microsoft\Edge\Application\msedge.exe"
) | Where-Object { Test-Path -LiteralPath $_ } | Select-Object -First 1
if (-not $edgeJanela) { throw 'Microsoft Edge não encontrado.' }

$shellJanela = New-Object -ComObject WScript.Shell
$atalhoJanela = $shellJanela.CreateShortcut((Join-Path ([Environment]::GetFolderPath('Desktop')) 'Chargar.lnk'))
$atalhoJanela.TargetPath = $edgeJanela
$atalhoJanela.Arguments = "--app=http://${ipJanela}:8765/ --window-size=420,720"
$atalhoJanela.Description = 'Conversa com o Chargar pela Tailscale'
$atalhoJanela.Save()
Write-Host 'Atalho Chargar criado no Desktop. A chave será pedida ao conectar.'
