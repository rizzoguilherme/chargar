<#
Como usar:
1. Adicione as alteracoes com 'git add'.
2. Execute 'powershell scripts/gitleaks-wsl.ps1' antes de comitar.
3. Faca o commit com 'SKIP=gitleaks git commit' enquanto o Smart App Control bloquear o gitleaks.exe no Windows.

Codigo de saida: 0 = staged limpo (pode comitar). Qualquer valor diferente de 0 = bloqueado (segredo detectado, scanner inoperante ou erro).
Nota: $ErrorActionPreference = Stop faz Write-Error terminar com rc 1 independentemente do exit numerico indicado internamente.
#>

$ErrorActionPreference = "Stop"

# Funcao interna para executar gitleaks stdin no WSL e validar relatorio JSON
function Invoke-GitleaksStdinScan {
    param(
        [Parameter(Mandatory = $true)]
        [AllowEmptyString()]
        [string]$InputText,
        [Parameter(Mandatory = $true)]
        [string]$Description
    )

    $tempReport = $null
    try {
        $tempReport = [System.IO.Path]::GetTempFileName()
    } catch {
        Write-Error "ERRO (fail-closed): Nao foi possivel criar arquivo temporario para $Description ($($_))."
        exit 12
    }

    $wslTempReport = (wsl -d Ubuntu -- wslpath -a -u "$tempReport" 2>$null)
    if (-not $wslTempReport -or $LASTEXITCODE -ne 0) {
        Remove-Item $tempReport -Force -ErrorAction SilentlyContinue
        Write-Error "ERRO (fail-closed): Falha ao mapear caminho temporario para WSL ($Description)."
        exit 4
    }
    $wslTempReport = $wslTempReport.Trim()

    try {
        # Enviar conteudo via stdin para o gitleaks no WSL
        $InputText | wsl -d Ubuntu -- bash -c "~/bin/gitleaks stdin --redact --report-format json --report-path '$wslTempReport' --no-banner; rc=`$?; exit `$rc"
        $wslExit = $LASTEXITCODE

        if (-not (Test-Path $tempReport)) {
            Write-Error "ERRO (fail-closed): Relatorio do gitleaks nao foi gerado para $Description."
            exit 5
        }

        $rawJson = Get-Content $tempReport -Raw
        if ([string]::IsNullOrWhiteSpace($rawJson)) {
            Write-Error "ERRO (fail-closed): Relatorio do gitleaks gerado vazio para $Description."
            exit 6
        }

        try {
            $parsed = ConvertFrom-Json $rawJson
        } catch {
            Write-Error "ERRO (fail-closed): Relatorio do gitleaks contem JSON invalido ($($_))."
            exit 7
        }

        $leakCount = 0
        if ($parsed) {
            if ($parsed -is [System.Array]) {
                $leakCount = $parsed.Count
            } else {
                $leakCount = 1
            }
        }

        return [PSCustomObject]@{
            ExitCode  = $wslExit
            LeakCount = $leakCount
            Findings  = $parsed
        }
    }
    finally {
        Remove-Item $tempReport -Force -ErrorAction SilentlyContinue
    }
}

# 1. Verificar se o WSL esta disponivel
$wslCheck = wsl --status 2>&1
if ($LASTEXITCODE -ne 0) {
    Write-Error "ERRO (fail-closed): WSL nao esta disponivel ou nao respondeu ($wslCheck)."
    exit 10
}

# 2. Verificar se o binario ~/bin/gitleaks existe e e executavel no WSL
$checkBin = "test -x ~/bin/gitleaks"
wsl -d Ubuntu -- bash -c "$checkBin"
if ($LASTEXITCODE -ne 0) {
    Write-Error "ERRO (fail-closed): Binario ~/bin/gitleaks ausente ou sem permissao de execucao no WSL Ubuntu."
    exit 11
}

# 3. AUTOTESTE OBRIGATORIO: canario sintetico montado em runtime
$canaryPrefix = "ghp_"
$canarySuffix = "0123456789abcdefghijklmnopqrstuvwxyz"
$canaryToken = $canaryPrefix + $canarySuffix
$canaryInput = "autotest_dummy_token = `"$canaryToken`""

$canaryResult = Invoke-GitleaksStdinScan -InputText $canaryInput -Description "autoteste canario"
if ($canaryResult.LeakCount -eq 0) {
    Write-Error "ERRO (fail-closed): Autoteste falhou! O scanner gitleaks esta cego ou inoperante (0 leaks detectados no canario)."
    exit 20
}

# 4. Obter diff staged gerado pelo git do Windows
$diffLines = git diff --cached --no-color -U0 2>$null
if ($LASTEXITCODE -ne 0) {
    Write-Error "ERRO (fail-closed): Falha ao obter diff staged pelo git do Windows."
    exit 2
}

$stagedDiff = ($diffLines -join "`n").Trim()

# Se nao houver nada em stage, nada a varrer
if ([string]::IsNullOrWhiteSpace($stagedDiff)) {
    Write-Host "Gitleaks (WSL pipe): nenhum arquivo ou diff em stage para varrer."
    exit 0
}

# 5. Varrer o diff real via stdin pipe
$scanResult = Invoke-GitleaksStdinScan -InputText $stagedDiff -Description "diff staged real"

if ($scanResult.LeakCount -gt 0) {
    Write-Error "Gitleaks detectou $($scanResult.LeakCount) segredo(s) no staged diff! Commit bloqueado."
    exit 1
}

if ($scanResult.ExitCode -ne 0) {
    Write-Error "Gitleaks finalizou com codigo de erro ($($scanResult.ExitCode))."
    exit $scanResult.ExitCode
}

Write-Host "Gitleaks (WSL pipe): staged diff limpo. Aprovado."
exit 0
