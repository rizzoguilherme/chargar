# Registra a tarefa "Central IA - Abrir": roda na sessao do dono (Interactive), sem argumento externo,
# e abre os pedidos que o MCP casa enfileirou em %LOCALAPPDATA%\central-ia\abrir.
# Uso (sem administrador): powershell -NoProfile -File scripts/registrar-tarefa-abrir.ps1
$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
$pythonw = Join-Path $repo '.venv\Scripts\pythonw.exe'
if (-not (Test-Path $pythonw)) { throw "pythonw nao encontrado em $pythonw" }
$acao = New-ScheduledTaskAction -Execute $pythonw -Argument '-m central_ia.pc_abrir_fila' -WorkingDirectory $repo
$principal = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" -LogonType Interactive -RunLevel Limited
$config = New-ScheduledTaskSettingsSet -ExecutionTimeLimit (New-TimeSpan -Minutes 1) -MultipleInstances Queue -AllowStartIfOnBatteries
Register-ScheduledTask -TaskName 'Central IA - Abrir' -Action $acao -Principal $principal -Settings $config -Force | Out-Null
Write-Output 'Tarefa "Central IA - Abrir" registrada.'
