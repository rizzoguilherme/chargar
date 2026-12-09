# Sobe o Redis leve no Ubuntu WSL (127.0.0.1:6379) se preciso e inicia o Chargar no PC
# (voz 127.0.0.1:8086, janela 127.0.0.1:8765). Le .env/chargar-pc.env; substitui iniciar-chargar-local.ps1.
$ErrorActionPreference = "Stop"
Set-Location (Split-Path -Parent $PSScriptRoot)

$redisUp = $false
try {
    $tcp = [System.Net.Sockets.TcpClient]::new("127.0.0.1", 6379)
    $tcp.Close()
    $redisUp = $true
} catch {
    $redisUp = $false
}

if (-not $redisUp -and (Get-Command wsl -ErrorAction SilentlyContinue)) {
    try {
        wsl -d Ubuntu -- redis-server --bind 127.0.0.1 --port 6379 --save "" --appendonly no --maxmemory 128mb --maxmemory-policy allkeys-lru --daemonize yes | Out-Null
    } catch {
        Write-Warning "Redis no WSL indisponivel; chargar_pc seguira sem cache."
    }
}

$py = if (Get-Command pythonw -ErrorAction SilentlyContinue) { "pythonw" } else { "python" }
Start-Process -FilePath $py -ArgumentList "-m", "central_ia.chargar_pc" -WindowStyle Hidden
