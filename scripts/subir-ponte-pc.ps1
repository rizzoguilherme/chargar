# Passos 3 e 5 de docs/ponte-de-agentes.md: chave, tarefa agendada e partida. Não imprime o token.
$keyFile = Join-Path $HOME '.oci\keys\bridge.key'
if (-not (Test-Path $keyFile)) {
    $bytes = New-Object byte[] 32
    [System.Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
    $token = [Convert]::ToBase64String($bytes) -replace '[+/=]',''
    Set-Content -NoNewline -Path $keyFile -Value $token
    icacls $keyFile /inheritance:r /grant:r "${env:USERNAME}:(RX)" | Out-Null
}
$action = New-ScheduledTaskAction -Execute "powershell.exe" -Argument "-WindowStyle Hidden -ExecutionPolicy Bypass -File C:\dev\central-ia\scripts\iniciar-ponte-pc.ps1"
$trigger = New-ScheduledTaskTrigger -AtLogOn
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1)
Register-ScheduledTask -TaskName "Central IA - Ponte do PC" -Action $action -Trigger $trigger -Settings $settings -Description "Ponte HTTP da Central IA (imagem via Codex)." -Force | Out-Null
Start-ScheduledTask -TaskName "Central IA - Ponte do PC"
Start-Sleep 5
Get-NetTCPConnection -LocalPort 8082 -State Listen | Select-Object LocalAddress, LocalPort
