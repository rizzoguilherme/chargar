# O operador executa uma vez; este script registra, mas nao inicia o Maestri.
$ErrorActionPreference = 'Stop'
$maestriExe = 'C:\Program Files\Maestri\Maestri.exe'
if (-not (Test-Path -LiteralPath $maestriExe -PathType Leaf)) {
    throw 'Maestri nao encontrado no caminho esperado.'
}
$maestriUser = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
$action = New-ScheduledTaskAction -Execute $maestriExe
$trigger = New-ScheduledTaskTrigger -AtLogOn -User $maestriUser
$trigger.Delay = 'PT45S'
$principal = New-ScheduledTaskPrincipal -UserId $maestriUser -LogonType Interactive -RunLevel Limited
$settings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew
Register-ScheduledTask -TaskName 'Central IA - Maestri' -Action $action -Trigger $trigger -Principal $principal -Settings $settings -Description 'Maestri no logon, sem elevacao; tambem permite abertura pelo Chargar.' -Force | Out-Null
