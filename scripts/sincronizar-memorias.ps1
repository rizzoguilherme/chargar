# Sincroniza memórias filtradas (PC -> e5 via cofre Obsidian/RAG bge-m3).
$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
$memDir = 'C:\dev\obsidian-central\memorias\pc'

if (-not (Test-Path $memDir)) {
    New-Item -ItemType Directory -Path $memDir -Force | Out-Null
}

& (Join-Path $PSScriptRoot 'sincronizar-cofre.ps1')
