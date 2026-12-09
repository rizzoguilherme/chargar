# Traz da e5 para o PC os documentos que o /salvar do Chargar gravou, de mao unica (e5 -> PC).
# NUNCA apaga nada, nem na e5 nem no PC: so copia o que falta no destino ou e mais novo na e5.
# O IP da e5 vem de .env\hosts-tailscale.txt (linha IP-E5=...), fora do git. Usa a chave do projeto;
# sem segredo aqui e sem imprimir IP nem chave. Precisa do OpenSSH do Windows (ssh e scp, versao 9+).
#
# Tarefa agendada (o operador cria uma vez, no PowerShell do PC; a cada 10 min, sem elevacao):
#   $repo = 'C:\dev\central-ia'
#   $acao = New-ScheduledTaskAction -Execute 'powershell.exe' -WorkingDirectory $repo -Argument "-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$repo\scripts\sincronizar-documentos.ps1`""
#   $gatilho = New-ScheduledTaskTrigger -Once -At (Get-Date) -RepetitionInterval (New-TimeSpan -Minutes 10)
#   $config = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -StartWhenAvailable
#   Register-ScheduledTask -TaskName 'Central IA - Sincronizar documentos' -Action $acao -Trigger $gatilho -Settings $config -Description 'Traz da e5 os documentos salvos pelo /salvar do Chargar.' -Force
# Primeiro teste: powershell -File scripts\sincronizar-documentos.ps1 (ou Start-ScheduledTask pelo nome).
param([string]$Destino = 'C:\dev\chargar-documentos')
$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
$remoto = '/home/ubuntu/central-ia/var/documentos'

$linha = Get-Content (Join-Path $repo '.env\hosts-tailscale.txt') | Where-Object { $_ -match '^IP-E5=' }
if (-not $linha) { throw 'IP-E5 ausente em .env\hosts-tailscale.txt' }
$ip = ($linha -split '=', 2)[1].Trim()
$chave = Join-Path $HOME '.ssh\oracle_vm_central_ia.key'
$opcoes = @('-i', $chave, '-o', 'IdentitiesOnly=yes', '-o', 'ConnectTimeout=20')

# Mesma regra do safe_name do /salvar (arquivo_sessao.py): sem caminho, sem "..", sem nome reservado do Windows.
$padrao = '^(\d+)\|([^\W_][\w .()-]{0,79}\.(pdf|docx|pptx|xlsx|txt|md))$'
$reservado = '^(con|prn|aux|nul|com[1-9]|lpt[1-9])$'

# %Ts = data de modificacao em segundos; -type f ignora pastas e links.
$lista = & ssh @opcoes "ubuntu@$ip" "find $remoto -maxdepth 1 -type f -printf '%Ts|%f\n'" 2>$null
if ($LASTEXITCODE -ne 0) { throw 'ssh falhou ao listar os documentos da e5 (a pasta existe? rode o reimplantar-e5.sh)' }

New-Item -ItemType Directory -Force -Path $Destino | Out-Null
$espera = Join-Path $env:TEMP 'documentos-chegando'
New-Item -ItemType Directory -Force -Path $espera | Out-Null
$copiados = 0
$falhas = 0
foreach ($item in @($lista)) {
    if ($item -notmatch $padrao) { continue }
    $segundos = [long]$Matches[1]
    $nome = $Matches[2]
    if ($nome.Contains('..') -or ($nome.Split('.')[0].Trim() -match $reservado)) { continue }
    $final = Join-Path $Destino $nome
    if (Test-Path -LiteralPath $final) {
        $local = [DateTimeOffset]::new((Get-Item -LiteralPath $final).LastWriteTimeUtc).ToUnixTimeSeconds()
        if ($segundos -le $local) { continue }
    }
    # Baixa para um nome temporario e so entao move: o MCP do PC nunca enxerga arquivo pela metade.
    $parcial = Join-Path $espera ([guid]::NewGuid().ToString('N') + '.part')
    & scp @opcoes -p "ubuntu@${ip}:$remoto/$nome" $parcial 2>$null
    if ($LASTEXITCODE -ne 0 -or -not (Test-Path -LiteralPath $parcial)) {
        $falhas++
        continue
    }
    Move-Item -LiteralPath $parcial -Destination $final -Force
    $copiados++
}
Write-Host "Documentos copiados: $copiados; falhas: $falhas"
if ($falhas -gt 0) { throw "$falhas arquivo(s) nao foram copiados; nada foi apagado" }
