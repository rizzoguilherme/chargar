# Deixa as tarefas do PC sem janela e com auto-recuperação.
# Rode UMA vez num PowerShell como administrador:
#   powershell -ExecutionPolicy Bypass -File C:\dev\central-ia\scripts\tarefas-pc-headless.ps1
# - Principal S4U: roda em sessão não interativa, sem console para fechar por engano
#   (a causa da queda do ASR foi "window-CLOSE event": o console foi fechado de fora).
# - ASR e Ponte: além do logon, um gatilho a cada 5 min; MultipleInstances=IgnoreNew só inicia se estiver parada.
# - Ativa o histórico do Agendador, para o próximo encerramento ficar registrado.
# Idempotente. Não toca em segredos, em "Central IA - Maestri" (app gráfico) nem no MCP/llama (já S4U).
$ErrorActionPreference = 'Stop'
$admin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $admin) { throw 'Abra o PowerShell como administrador.' }

$u = "$env:USERDOMAIN\$env:USERNAME"
$principal = New-ScheduledTaskPrincipal -UserId $u -LogonType S4U -RunLevel Limited
$logon = New-ScheduledTaskTrigger -AtLogOn -User $u
$cada5 = New-ScheduledTaskTrigger -Once -At (Get-Date).Date -RepetitionInterval (New-TimeSpan -Minutes 5) -RepetitionDuration (New-TimeSpan -Days 3650)

# Altera a tarefa existente (em vez de trocar o bloco Settings inteiro, que gera XML inválido).
foreach ($n in 'Central IA - ASR do PC', 'Central IA - Ponte do PC') {
    $t = Get-ScheduledTask -TaskName $n
    $t.Principal = $principal
    $t.Triggers = @($logon, $cada5)
    $t.Settings.DisallowStartIfOnBatteries = $false
    $t.Settings.StopIfGoingOnBatteries = $false
    $t.Settings.MultipleInstances = 'IgnoreNew'
    $t.Settings.ExecutionTimeLimit = 'PT0S' # sem limite: o padrão de 72 h derrubava a Ponte a cada 3 dias
    Register-ScheduledTask -TaskName $n -InputObject $t -Force | Out-Null
    Write-Host "OK: $n (S4U, logon + a cada 5 min)"
}
$t = Get-ScheduledTask -TaskName 'Central IA - Sincronizar documentos'
$t.Principal = $principal
Register-ScheduledTask -TaskName $t.TaskName -InputObject $t -Force | Out-Null
Write-Host 'OK: Central IA - Sincronizar documentos (S4U)'

wevtutil sl Microsoft-Windows-TaskScheduler/Operational /e:true
Write-Host 'OK: histórico do Agendador ligado'
Write-Host 'Pronto. Teste: mande um áudio e um /claude pelo Telegram (a Ponte agora roda sem sessão interativa).'
