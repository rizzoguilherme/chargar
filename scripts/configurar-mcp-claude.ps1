# Configura os conectores MCP recomendados no Claude Code oficial do PC (OPCIONAL).
# NOTA: O uso desses MCPs pela ponte é opcional; o Chargar executa ferramentas MCP diretamente na VM e5.
# Este script pode ser utilizado caso o operador deseje configurar os mesmos conectores no Claude Code CLI local.
# Idempotente: verifica se cada servidor já está registrado no escopo user (~/.claude.json) antes de adicionar.
# Todo 'claude mcp add' leva --scope user porque a ponte executa o Claude em diretório temporário isolado.
# Segredos são lidos diretamente dos arquivos em ~/.oci/keys sem ecoar no terminal nem gravar em log.
$ErrorActionPreference = 'Stop'

function Get-UserMcpNames {
    $claudeJson = Join-Path $HOME '.claude.json'
    if (Test-Path $claudeJson) {
        try {
            $data = Get-Content -Raw $claudeJson | ConvertFrom-Json
            if ($data.mcpServers) {
                return @($data.mcpServers.PSObject.Properties.Name)
            }
            # Se mcpServers estiver ausente ou vazio, devolve lista vazia sem falhar nem abortar
            return @()
        } catch {
            # Se falhar a leitura direta do JSON, recorre ao claude mcp list
        }
    }
    try {
        $raw = claude mcp list 2>$null | Out-String
        return @($raw)
    } catch {
        return @()
    }
}

$userServers = Get-UserMcpNames

function Is-Configured($name, $list) {
    if ($list -is [array] -and $list.Count -gt 0 -and ($list[0] -is [string]) -and ($list -contains $name)) {
        return $true
    }
    $asString = $list -join "`n"
    return ($asString -match "(^|\s)${name}(\s|:)")
}

# 1. Tavily (busca na web)
if (-not (Is-Configured 'tavily' $userServers)) {
    Write-Host 'Configurando MCP: tavily (--scope user)...'
    claude mcp add --scope user --transport http tavily https://mcp.tavily.com/mcp/
    if ($LASTEXITCODE -ne 0) {
        throw "Falha ao adicionar MCP tavily (codigo $LASTEXITCODE)."
    }
} else {
    Write-Host 'MCP tavily ja configurado no escopo user.'
}

# 2. Exa (busca neural/web com x-api-key)
if (-not (Is-Configured 'exa' $userServers)) {
    $exaKeyFile = Join-Path $HOME '.oci\keys\exa'
    if (Test-Path $exaKeyFile) {
        $exaKey = (Get-Content -Raw $exaKeyFile).Trim()
        Write-Host 'Configurando MCP: exa (--scope user)...'
        # Passa o header sem imprimir a chave
        claude mcp add --scope user --transport http exa https://mcp.exa.ai/mcp --header "x-api-key: $exaKey"
        if ($LASTEXITCODE -ne 0) {
            throw "Falha ao adicionar MCP exa (codigo $LASTEXITCODE)."
        }
    } else {
        Write-Warning "Arquivo de chave $exaKeyFile ausente. Pulando configuracao do MCP exa."
    }
} else {
    Write-Host 'MCP exa ja configurado no escopo user.'
}

# 3. Firecrawl (leitura e extracao web profunda)
if (-not (Is-Configured 'firecrawl' $userServers)) {
    Write-Host 'Configurando MCP: firecrawl (--scope user)...'
    claude mcp add --scope user --transport http firecrawl https://mcp.firecrawl.dev/v2/mcp-oauth
    if ($LASTEXITCODE -ne 0) {
        throw "Falha ao adicionar MCP firecrawl (codigo $LASTEXITCODE)."
    }
} else {
    Write-Host 'MCP firecrawl ja configurado no escopo user.'
}

# 4. Context7 (documentacao de bibliotecas e pacotes)
if (-not (Is-Configured 'context7' $userServers)) {
    Write-Host 'Configurando MCP: context7 (--scope user)...'
    claude mcp add --scope user --transport http context7 https://mcp.context7.com/mcp
    if ($LASTEXITCODE -ne 0) {
        throw "Falha ao adicionar MCP context7 (codigo $LASTEXITCODE)."
    }
} else {
    Write-Host 'MCP context7 ja configurado no escopo user.'
}

# 5. Sequential Thinking (raciocinio encadeado stdio npx)
if (-not (Is-Configured 'sequential-thinking' $userServers)) {
    Write-Host 'Configurando MCP: sequential-thinking (--scope user)...'
    claude mcp add --scope user sequential-thinking -- npx -y @modelcontextprotocol/server-sequential-thinking@2.0.0
    if ($LASTEXITCODE -ne 0) {
        throw "Falha ao adicionar MCP sequential-thinking (codigo $LASTEXITCODE)."
    }
} else {
    Write-Host 'MCP sequential-thinking ja configurado no escopo user.'
}

Write-Host 'Configuracao de conectores MCP concluida.'
