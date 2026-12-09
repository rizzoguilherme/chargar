# O operador executa uma vez; registra e não inicia. Cria o token da voz se ainda não existir.
$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
$keys = Join-Path $HOME '.oci\keys'
$token = Join-Path $keys 'tts.key'
New-Item -ItemType Directory -Force -Path $keys | Out-Null
if (-not (Test-Path -LiteralPath $token)) {
    $bytes = New-Object byte[] 32
    [System.Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
    [IO.File]::WriteAllText($token, [Convert]::ToBase64String($bytes))
}
$user = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
$launcher = Join-Path $repo 'scripts\iniciar-tts-pc.ps1'
$action = New-ScheduledTaskAction -Execute 'powershell.exe' -Argument "-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$launcher`"" -WorkingDirectory $repo
$trigger = New-ScheduledTaskTrigger -AtLogOn -User $user
$trigger.Delay = 'PT30S'
$principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Limited
$settings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew
Register-ScheduledTask -TaskName 'Central IA - TTS do PC' -Action $action -Trigger $trigger -Principal $principal -Settings $settings -Description 'Servidor de voz local do Chargar (porta 8083).' -Force | Out-Null
