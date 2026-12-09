# Copia as notas .md do Obsidian (C:/dev/obsidian-central) para a e5, de mao unica (PC -> e5).
# Usado pela tarefa agendada "Central IA - Sincronizar cofre". O IP da e5 vem de
# .env\hosts-tailscale.txt (linha IP-E5=...), fora do git. Usa a chave do projeto; sem segredo aqui.
# A e5 recebe em ~/vault-copia.novo e so troca por ~/vault-copia se o scp deu certo; .sync-ok marca a hora.
$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
$cofre = 'C:\dev\obsidian-central'

$linha = Get-Content (Join-Path $repo '.env\hosts-tailscale.txt') | Where-Object { $_ -match '^IP-E5=' }
if (-not $linha) { throw 'IP-E5 ausente em .env\hosts-tailscale.txt' }
$ip = ($linha -split '=', 2)[1].Trim()
$chave = Join-Path $HOME '.ssh\oracle_vm_central_ia.key'
$opcoes = @('-i', $chave, '-o', 'IdentitiesOnly=yes')

# So .md, sem pastas ocultas nem copilot (o indexador tambem as ignora).
$tmp = Join-Path $env:TEMP 'vault-copia-envio'
if (Test-Path $tmp) { Remove-Item -Recurse -Force $tmp }
robocopy $cofre $tmp '*.md' /S /XD .obsidian .git .trash copilot /NFL /NDL /NJH /NJS /NP | Out-Null
if ($LASTEXITCODE -ge 8) { throw "robocopy falhou ($LASTEXITCODE)" }
# O robocopy so exclui pastas por nome: qualquer outra pasta oculta (.private...) sai da copia aqui.
Get-ChildItem $tmp -Recurse -Directory -Force |
    Where-Object { $_.Name.StartsWith('.') } |
    Sort-Object { $_.FullName.Length } -Descending |
    Remove-Item -Recurse -Force -ErrorAction SilentlyContinue
if (Get-ChildItem $tmp -Recurse -Directory -Force | Where-Object { $_.Name.StartsWith('.') }) { throw 'pasta oculta nao removida; nada foi enviado' }

& ssh @opcoes "ubuntu@$ip" 'rm -rf ~/vault-copia.novo'
if ($LASTEXITCODE -ne 0) { throw 'ssh falhou ao preparar a pasta nova' }
& scp @opcoes -rp $tmp "ubuntu@${ip}:vault-copia.novo"
if ($LASTEXITCODE -ne 0) { throw 'scp falhou; a copia atual na e5 foi mantida' }
& ssh @opcoes "ubuntu@$ip" 'set -e; chmod -R u+rwX ~/vault-copia.novo; rm -rf ~/vault-copia.velho; [ -d ~/vault-copia ] && mv ~/vault-copia ~/vault-copia.velho; mv ~/vault-copia.novo ~/vault-copia || { [ -d ~/vault-copia.velho ] && mv ~/vault-copia.velho ~/vault-copia; exit 1; }; touch ~/vault-copia/.sync-ok; rm -rf ~/vault-copia.velho'
if ($LASTEXITCODE -ne 0) { throw 'ssh falhou ao trocar a pasta' }
Remove-Item -Recurse -Force $tmp
