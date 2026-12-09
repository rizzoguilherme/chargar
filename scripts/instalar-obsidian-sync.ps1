# Sincronia do cofre do Obsidian NOS DOIS SENTIDOS entre o PC e a e5 (Syncthing, só pela Tailscale).
# O DONO roda, num PowerShell (não precisa de administrador), na raiz do repo:
#   powershell -ExecutionPolicy Bypass -File scripts\instalar-obsidian-sync.ps1
# Faz: instala o Syncthing no PC (winget) e na e5 (apt); configura os dois com o mesmo helper
# (scripts\syncthing_config.py): sem descoberta global, sem relay, só o par por IP da Tailscale;
# pasta PC C:\dev\obsidian-central <-> e5 /home/ubuntu/obsidian-central. Depois rode, no Git Bash:
#   bash scripts/instalar-obsidian-mcp-e5.sh
$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
Set-Location $repo
$cofre = 'C:\dev\obsidian-central'
$linhas = Get-Content (Join-Path $repo '.env\hosts-tailscale.txt')
$ipE5 = (($linhas | Where-Object { $_ -match '^IP-E5=' }) -split '=', 2)[1].Trim()
$ipPc = (($linhas | Where-Object { $_ -match '^IP-PC=' }) -split '=', 2)[1].Trim()
$chave = Join-Path $HOME '.ssh\oracle_vm_central_ia.key'
$ssh = @('-i', $chave, '-o', 'IdentitiesOnly=yes')
$python = Join-Path $repo '.venv\Scripts\python.exe'
$helper = Join-Path $PSScriptRoot 'syncthing_config.py'

Write-Host '1/5 Syncthing no PC'
if (-not (Get-Command syncthing -ErrorAction SilentlyContinue)) {
    winget install --id Syncthing.Syncthing -e --accept-source-agreements --accept-package-agreements
}
$exe = (Get-Command syncthing -ErrorAction SilentlyContinue).Source
if (-not $exe) {
    $exe = (Get-ChildItem "$env:LOCALAPPDATA\Microsoft\WinGet\Packages" -Recurse -Filter syncthing.exe -ErrorAction SilentlyContinue | Select-Object -First 1).FullName
}
if (-not $exe) { throw 'syncthing.exe não encontrado após o winget; abra um novo terminal e rode de novo' }
if (-not (Get-Process syncthing -ErrorAction SilentlyContinue)) {
    Start-Process $exe -ArgumentList '--no-browser', '--no-restart' -WindowStyle Hidden
}
$cfg = "$env:LOCALAPPDATA\Syncthing\config.xml"
for ($i = 0; $i -lt 30 -and -not (Test-Path $cfg); $i++) { Start-Sleep 2 }
Start-Sleep 5
# Inicia no logon, sem janela (tarefa do próprio usuário).
if (-not (Get-ScheduledTask -TaskName 'Central IA - Syncthing' -ErrorAction SilentlyContinue)) {
    $acao = New-ScheduledTaskAction -Execute $exe -Argument '--no-browser --no-restart'
    Register-ScheduledTask -TaskName 'Central IA - Syncthing' -Action $acao -Trigger (New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME) -Settings (New-ScheduledTaskSettingsSet -ExecutionTimeLimit 0 -AllowStartIfOnBatteries) | Out-Null
}

Write-Host '2/5 Syncthing na e5'
& ssh @ssh "ubuntu@$ipE5" 'sudo apt-get install -y syncthing >/dev/null && sudo systemctl enable --now syncthing@ubuntu && sleep 8 && systemctl is-active syncthing@ubuntu'
if ($LASTEXITCODE -ne 0) { throw 'instalação do Syncthing na e5 falhou' }
& scp @ssh $helper "ubuntu@${ipE5}:/tmp/syncthing_config.py"

Write-Host '3/5 IDs dos dois lados'
$idPc = (& $python $helper id).Trim()
$idE5 = (& ssh @ssh "ubuntu@$ipE5" 'python3 /tmp/syncthing_config.py id').Trim()
if ($idPc.Length -lt 50 -or $idE5.Length -lt 50) { throw 'não consegui ler os IDs do Syncthing' }

Write-Host '4/5 Configurando os dois lados'
& $python $helper configure --listen "tcp://${ipPc}:22000" --peer-id $idE5 --peer-name e5 --peer-addr "tcp://${ipE5}:22000" --folder-path $cofre
& ssh @ssh "ubuntu@$ipE5" "python3 /tmp/syncthing_config.py configure --listen tcp://${ipE5}:22000 --peer-id $idPc --peer-name pc --peer-addr tcp://${ipPc}:22000 --folder-path /home/ubuntu/obsidian-central; rm -f /tmp/syncthing_config.py"

Write-Host '5/5 Pronto. A primeira sincronia leva alguns minutos (cofre ~100 MB).'
Write-Host 'Acompanhe em http://127.0.0.1:8384 (PC). Quando as duas pontas ficarem "Atualizado", rode: bash scripts/instalar-obsidian-mcp-e5.sh'
