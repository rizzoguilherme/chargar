# Ponte de Agentes (PC)

A **Ponte de Agentes** permite ao Chargar (rodando na VM e5) delegar a geração de imagens ao CLI oficial Codex instalado no PC do operador, aproveitando os recursos locais sem expor dados privados nem consumir APIs pagas por token.

> [!IMPORTANT]
> **Regra de Privacidade do `delegar`:** Para assegurar que dados sensíveis não vazem para terceiros ou conectores externos, a ferramenta local `delegar` é **bloqueada** se qualquer servidor MCP (como `casa`, `memoria`, Notion ou Obsidian) tiver sido consultado na mesma mensagem do dono no Telegram — seja por chamada direta de ferramenta ou dentro de um script `execute_code`. A marca de consulta a servidores é reiniciada a cada nova mensagem enviada pelo dono.

---

## 1. Arquitetura

```
Telegram ──▶ Chargar (VM e5) ──ferramenta local delegar──▶ Ponte HTTP (PC :8082)
                                                                 │
                                                                 ▼
                                                          `kind = "imagem"`
                                                          Executa: Codex CLI (`codex exec`)
                                                          Isolamento: CWD temporário limpo
                                                          Ferramenta: Somente image_gen
                                                          Saída: var/ponte/saida/<uuid>/*.png
```

As pesquisas e buscas web/documentação são feitas diretamente pelos servidores MCP configurados no Chargar (Gemma na e5); a ponte fica dedicada exclusivamente à geração de imagens.

---

## 2. Variáveis de Ambiente e Arquivos

### No PC do operador

- **`BRIDGE_HOST`**: IP Tailscale do PC (`<IP-PC>`), obtido de `.env\hosts-tailscale.txt`.
- **`BRIDGE_PORT`**: Porta do serviço HTTP (padrão: `8082`).
- **`BRIDGE_TOKEN_FILE`**: Caminho para o token Bearer compartilhado. Padrão: `~/.oci/keys/bridge.key`.
- **`BRIDGE_OUT_DIR`**: Pasta onde imagens e artefatos gerados são salvos. Padrão: `var/ponte/saida`.
- **`NOTION_DEFAULT_PARENT_ID`**: ID da página padrão no Notion onde novas páginas são criadas se pai não for informado. No script `iniciar-mcp-pc.ps1`, é carregado a partir do arquivo `.env\notion-pai.txt` (fora do git), sem imprimir seu valor.

### Na VM e5 (Chargar)

- **`BRIDGE_URL`**: `http://<IP-PC>:8082` (só a URL base; o cliente acrescenta `/v1/tasks`). Fica em `.env/hosts.env` da e5
- **`BRIDGE_TOKEN_FILE`**: `/home/ubuntu/central-ia/.env/bridge.key`, modo 600, com o mesmo conteúdo do `~/.oci/keys/bridge.key` do PC (copiado por `scp`).

---

## 3. Geração da Chave de Autenticação (`bridge.key`)

No PowerShell do PC:

```powershell
$keyFile = Join-Path $HOME '.oci\keys\bridge.key'
if (-not (Test-Path $keyFile)) {
    $bytes = New-Object byte[] 32
    [System.Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
    $token = [Convert]::ToBase64String($bytes) -replace '[+/=]',''
    New-Item -ItemType Directory -Force (Split-Path $keyFile) | Out-Null
    Set-Content -NoNewline -Path $keyFile -Value $token
    # Permissão restrita no Windows: herança desativada e concessão de RX ao usuário
    icacls $keyFile /inheritance:r /grant:r "${env:USERNAME}:(RX)"
    Write-Host "Chave gerada em $keyFile"
} else {
    Write-Host "Chave ja existente em $keyFile"
}
```

Copie esse mesmo conteúdo para a VM e5 em `~/.oci/keys/bridge.key` com permissão restrita:
```bash
chmod 600 ~/.oci/keys/bridge.key
```

---

## 4. Configuração dos Conectores MCP no Claude Code (Opcional)

> [!NOTE]
> **Conectores no Claude são opcionais:** A partir da decisão de 03/11/2026, os MCPs de busca e documentação (Tavily, Exa, Firecrawl, Context7) rodam diretamente no Chargar (VM e5). A configuração abaixo e o script `scripts/configurar-mcp-claude.ps1` são estritamente opcionais, mantidos apenas caso o operador deseje usar os mesmos conectores interativamente no Claude Code local no terminal.

O Claude Code no PC utiliza conectores MCP oficiais para pesquisas sem acesso a arquivos locais do sistema. Como o executor da ponte roda o Claude em uma pasta temporária isolada, todos os servidores MCP devem ser configurados com o escopo de usuário (`--scope user`), gravando suas definições em `~/.claude.json`.

> [!WARNING]
> **Segurança do `~/.claude.json`:** Ao configurar o conector `exa`, a chave de API é passada via cabeçalho HTTP e gravada em texto puro em `~/.claude.json` (além de figurar nos argumentos do processo durante a execução do comando `add`). Por esse motivo, o arquivo `~/.claude.json` passa a ser considerado sensível no PC do operador.
>
> **Autenticação interativa (OAuth):** Conectores como `firecrawl` (que utiliza `/v2/mcp-oauth`) e potencialmente `tavily` exigem que o operador complete a autenticação OAuth interativamente **uma única vez** no Claude Code interativo (usando o comando `/mcp` no terminal). O modo não-interativo headless da ponte (`claude -p`) não realiza fluxos de autenticação interativa.

Execute o script de configuração idempotente:
```powershell
powershell -ExecutionPolicy Bypass -File scripts\configurar-mcp-claude.ps1
```

O script adiciona com segurança no escopo do usuário (`--scope user`):
- **tavily**: busca web via `https://mcp.tavily.com/mcp/`
- **exa**: busca semântica via `https://mcp.exa.ai/mcp` (chave lida de `~/.oci/keys/exa` via cabeçalho)
- **firecrawl**: extração web profunda via `https://mcp.firecrawl.dev/v2/mcp-oauth`
- **context7**: busca de documentação de bibliotecas via `https://mcp.context7.com/mcp`
- **sequential-thinking**: servidor local stdio fixado na versão `@2.0.0` (`@modelcontextprotocol/server-sequential-thinking@2.0.0`)

---

## 5. Tarefa Agendada no Windows ("Central IA - Ponte do PC")

Para que a ponte inicialize automaticamente com o sistema ou reinicie sob demanda sem depender de um terminal interativo:

### Comando de criação no PowerShell (como Administrador ou usuário padrão):

```powershell
$action = New-ScheduledTaskAction -Execute "powershell.exe" -Argument "-WindowStyle Hidden -ExecutionPolicy Bypass -File C:\dev\central-ia\scripts\iniciar-ponte-pc.ps1"
$trigger = New-ScheduledTaskTrigger -AtLogOn
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1)
Register-ScheduledTask -TaskName "Central IA - Ponte do PC" -Action $action -Trigger $trigger -Settings $settings -Description "Servidor de ponte HTTP da Central IA para delegar imagens ao Codex."
```

Para iniciar a tarefa manualmente:
```powershell
Start-ScheduledTask -TaskName "Central IA - Ponte do PC"
```

O log de execução fica em `var\ponte-pc.log`.

---

## 6. Como Testar

### 1. Teste local via curl no PC:
```powershell
$token = (Get-Content -Raw "$HOME\.oci\keys\bridge.key").Trim()
$ip = ((Get-Content .env\hosts-tailscale.txt | Select-String '^IP-PC=') -split '=')[1].Trim()
$body = @{ kind = "imagem"; prompt = "Um circulo azul minimalista"; timeout_s = 60 } | ConvertTo-Json

Invoke-RestMethod -Uri "http://${ip}:8082/v1/tasks" -Method Post -Headers @{ Authorization = "Bearer $token" } -ContentType "application/json" -Body $body
```

### 2. Teste a partir do Chargar (Telegram):
Envie uma mensagem solicitando geração de imagem:
- *"Gere uma imagem conceitual de uma ponte futurista conectando inteligências."*

---

## 7. Estado em produção (03/11/2026)

- **Subir a ponte:** `scripts/subir-ponte-pc.ps1` gera a chave (se faltar), registra a tarefa "Central IA - Ponte do PC" e a inicia. Exige PowerShell **como administrador**: `powershell -ExecutionPolicy Bypass -File C:\dev\central-ia\scripts\subir-ponte-pc.ps1`. A ponte e o MCP do PC rodam elevados; reiniciar exige administrador (`Stop-ScheduledTask`, `taskkill /PID <pid> /T /F`, `Start-ScheduledTask`).
- **Imagem:** o Codex grava em `~/.codex/generated_images/<sessão>/`. `run_codex_image` copia para a pasta de saída as imagens de pastas de sessão **novas** (criadas durante a tarefa), no máximo 4, com `O_EXCL` e sem seguir link. O `delegar` devolve o nome do arquivo.
- **No Notion e no Obsidian:** use `imagem: "ultima"` (a mais recente da saída da ponte); o modelo nunca deve inventar nome nem URL.
- **Só imagem:** `TASK_KINDS = ('imagem',)`; pesquisa e documentação usam os MCPs de nuvem do Chargar, não a ponte.
