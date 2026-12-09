# Texto chega pelo stdin, nunca como comando PowerShell. WAV temporário é criado pelo chamador.
$ErrorActionPreference = 'Stop'
[Console]::InputEncoding = [System.Text.Encoding]::UTF8
$request = [Console]::In.ReadToEnd() | ConvertFrom-Json
Add-Type -AssemblyName System.Speech
$speaker = New-Object System.Speech.Synthesis.SpeechSynthesizer
try {
    $voice = $speaker.GetInstalledVoices() | Where-Object {
        $_.Enabled -and $_.VoiceInfo.Culture.Name -eq 'pt-BR'
    } | Select-Object -First 1
    if (-not $voice) { throw 'Voz SAPI pt-BR indisponivel' }
    $speaker.SelectVoice($voice.VoiceInfo.Name)
    $speaker.SetOutputToWaveFile($request.output)
    $speaker.Speak($request.text)
} finally {
    $speaker.Dispose()
}
