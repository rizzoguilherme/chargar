# Registra a tarefa "Central IA - Runner E2E": laco que consulta o GitHub a cada 60 s e roda o E2E
# contra o Bot de teste no Telegram Web (precisa da sessao do dono: Interactive, janela visivel).
# Pre-requisitos do operador: `pip install playwright` e `playwright install chromium` no .venv, login
# da conta de teste no perfil var\e2e-profile (uma vez) e .env\runner-e2e.env preenchido.
# Uso (sem administrador): powershell -NoProfile -File scripts/registrar-tarefa-runner.ps1
$ErrorActionPreference = 'Stop'
# A tarefa aponta para a arvore onde ESTE script roda (worktree ou checkout): rode-o a partir da que deve ficar valendo.
$repo = Split-Path -Parent $PSScriptRoot
$pythonw = Join-Path $repo '.venv\Scripts\pythonw.exe'
if (-not (Test-Path $pythonw)) { throw "pythonw nao encontrado em $pythonw" }
$acao = New-ScheduledTaskAction -Execute $pythonw -Argument '-m central_ia.runner_e2e' -WorkingDirectory $repo
$gatilho = New-ScheduledTaskTrigger -AtLogOn -User "$env:USERDOMAIN\$env:USERNAME"
$principal = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" -LogonType Interactive -RunLevel Limited
$config = New-ScheduledTaskSettingsSet -ExecutionTimeLimit ([TimeSpan]::Zero) -MultipleInstances IgnoreNew -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1)
Register-ScheduledTask -TaskName 'Central IA - Runner E2E' -Action $acao -Trigger $gatilho -Principal $principal -Settings $config -Force | Out-Null
Write-Output 'Tarefa "Central IA - Runner E2E" registrada (inicia no logon; para iniciar agora: Start-ScheduledTask).'
