# Primeiro marco de orquestração

Implementação experimental em Python 3.11+, sem dependências novas de produção.
Há protocolo, persistência SQLite, aplicação recuperável de arquivos, fluxo com revisão
independente, passagem por checkpoint e interface de terminal. **O fluxo real com
passagem de coordenação foi comprovado:** Codex limitado → Claude coordena → executor
local → Docker aprovado → Codex revisa após reset → `completed`.
Evidência de 16/10/2026: tarefa (ID omitido), registrada no
HANDOFF pelo Claude e conferida no SQLite. Isso não habilita Gemini nem garante cotas futuras.

## Estado comprovado e pendências

| Parte | Evidência / condição |
| --- | --- |
| Protocolo e máquina de estados | Testes sem rede com contratos estritos e mensagens correlacionadas |
| Persistência e arquivos | Testes de transições concorrentes, snapshots, hashes, locks e crash/restart |
| Passagem de coordenação | Testes simulados e prova real: limite de uso do Codex levou à coordenação Claude; Codex revisou após reset |
| Executor OmniRoute | Proposta real validada pelo Docker; testes de transporte cobrem falhas, limites, timeout e redirecionamento |
| CLIs oficiais | Claude 2.1.300 e Codex 0.162.1: autenticação oficial e resposta sintética real confirmadas |
| Contenção das CLIs | Windows Job Object, limites de saída/tempo, hooks/ferramentas desativados; políticas não auditadas bloqueiam habilitação |
| Aceitação do Python gerado | Docker com imagem local fixa, sem rede, usuário sem privilégios, mounts somente leitura e limpeza reconciliável; prova sintética passou |
| Gemini | Transporte implementado para 0.64.0; desabilitado: usuário relatou recusa de login por cliente não mais suportado pelo serviço |

`check` retornar 0 significa que o inventário offline terminou. Isso não declara agentes
disponíveis. `check --live` retorna 2 enquanto houver integrações bloqueadas, mesmo se
OmniRoute responder. Não há opção de linha de comando para ignorar os bloqueios.

## Operação

Na raiz `C:\dev\central-ia`, com o ambiente existente:

```powershell
.venv/Scripts/python.exe -m central_ia check
.venv/Scripts/python.exe -m central_ia check --live --agent codex
.venv/Scripts/python.exe -m central_ia check --live --agent claude
.venv/Scripts/python.exe -m central_ia check --live --agent gemini
.venv/Scripts/python.exe -m central_ia check --live --agent verifier
.venv/Scripts/python.exe -m central_ia run --task examples/text_task.json
.venv/Scripts/python.exe -m central_ia status --task-id <UUID>
.venv/Scripts/python.exe -m central_ia resume --task-id <UUID>
```

`run` registra uma tarefa e informa o UUID. Codex/Claude são habilitados somente com
prova local correspondente ao executável e aos argumentos atuais; cada chamada revalida
versão, autenticação e presença de políticas. A prova não garante disponibilidade futura.
Sem chave OmniRoute no ambiente, uma nova execução não consegue invocar o executor. `resume` reavalia os
agentes a partir da etapa persistida. Os códigos de saída são 0 para `completed`, 2 para
espera/atenção e 1 para `failed`. Não apagar banco nem editar hashes para forçar retomada.
Tentativa cujo processo não tem término confirmado exige intervenção, sem novo escritor.

O estado fica em `.central-ia/state.sqlite3`; cada tarefa tem seu workspace sintético
em `.central-ia/tasks/<UUID>/workspace/`. Propostas, mensagens e versões anteriores de
arquivos permanecem no estado local, ignorado pelo Git. Logs operacionais contêm apenas
UUIDs, nomes técnicos de agentes, estados e códigos. `status` não despeja código ou mensagens.

Uma tarefa contém exatamente `objective` e `allowed_files`. Comandos nunca vêm do JSON.
Os arquivos são relativos ao workspace sintético, limitados a quatro, com até 32 KiB
por arquivo; envelopes têm até 64 KiB. Caminhos absolutos, drive/UNC, travessia, aliases
Windows, links/reparse points e hardlinks são recusados. O lock vale por workspace.
A checagem de caminhos não substitui uma sandbox contra um processo hostil no host.

Cada chamada é contabilizada antes de invocar o agente. Há até dez chamadas por tarefa,
uma repetição de formato por solicitação e duas rodadas de correção. Permissão recusada,
timeout isolado e erro desconhecido exigem atenção; somente `limited`/`unavailable`
permitem selecionar substituto. As CLIs não têm sinal nativo de quota reconhecido nesta
versão: as fixtures não são evidência de erros reais. HTTP 429 do endpoint local é sinal
explícito de limitação, sem estimativa de percentuais ou custo.

### Medir uma tarefa

Uma tarefa é uma janela de tempo. Ao fechá-la, `scripts/tarefa.py` lê, somente leitura, os
tokens do coordenador nas transcrições do Claude Code (`~/.claude/projects/<pasta>/**/*.jsonl`,
incluindo subagentes) e as chamadas do executor no OmniRoute (`call_logs` de
`~/.omniroute/storage.sqlite`, com falhas e fallback). Grava tudo em `.central-ia/usage.sqlite3`.
Não lê texto de prompt nem de resposta.

```powershell
.venv/Scripts/python.exe scripts/tarefa.py inicio ID --tipo T --modo delegada|direta --sensibilidade publica|interna
.venv/Scripts/python.exe scripts/tarefa.py fim ID --situacao concluida|abandonada
.venv/Scripts/python.exe scripts/tarefa.py importar ID
.venv/Scripts/python.exe scripts/tarefa.py relatorio [ID]
```

`fim` lê as duas fontes antes de fechar: se o OmniRoute estiver ausente ou bloqueado, a tarefa
continua aberta. `importar` relê a janela de uma tarefa fechada sem duplicar. `relatorio ID`
mostra os quatro contadores do coordenador como vieram (sem peso nem custo) e as chamadas do
executor; sem ID, compara a média de tokens do coordenador por tipo, delegada × direta, só de
tarefas concluídas. A janela pega toda sessão do Claude Code aberta no projeto nesse intervalo.

## Executor na worktree

O executor agêntico (OpenCode, combo `local-coding`) trabalha numa worktree git isolada, só
com as skills `executor-local` e `secure-coding`, e nunca com dados reais.

1. **Criar:** `.venv/Scripts/python.exe scripts/worktree_tarefa.py criar ID` cria a worktree e a
   branch `tarefa/ID` e imprime o caminho e o comando do OpenCode.
2. **Brief:** o coordenador escreve `<wt>/.tarefa/brief.md` (objetivo, arquivos, critério de
   pronto, `tipo` e `sensibilidade`) e confere com `scripts/brief.py verificar`. Exemplo em
   `examples/tarefa_sintetica/brief.md`.
3. **Rodar (operador):** o comando impresso, no PowerShell onde está
   `OPENCODE_OMNIROUTE_LOCAL_KEY`:
   `cd "<wt>"; $env:OPENCODE_DISABLE_CLAUDE_CODE='1'; opencode run --standalone --title ID "<protocolo>"`.
   O protocolo vai no prompt (o gpt-oss:20b não chama a skill por conta própria): gravar
   `.tarefa/resultado.md` com `em_andamento` no início, rodar `## Pronto quando`, no máximo 3
   tentativas, terminar com `concluida` ou `falhou`. A skill `executor-local` é a referência.
4. **Conferir:** `<wt>/.tarefa/resultado.md` com `tentativas` ≤ 3; o teste do brief passa na
   worktree; `git -C <wt> status --porcelain` mostra só os arquivos do brief; o
   `git status --porcelain` do principal fica igual ao de antes.
5. **Integrar:** à mão, pelo coordenador, em commit pequeno depois da revisão.
6. **Limpeza (operador):** `scripts/worktree_tarefa.py limpeza ID` imprime os comandos.

Na prova da F2 o OpenCode negou `curl`, `git log` e escrita fora da worktree. A trava `*.env`
não foi exercitada (o modelo recusou antes) e `python -m unittest` está liberado de propósito;
ambas são pendências. A primeira chamada usa 2.919 tokens de entrada, o que deixa 29.849 do
contexto de 32.768 do Ollama para o trabalho. Falhas `server_error` 500 do Ollama aparecem
no relatório da tarefa como falhas e fallbacks do executor.

## OmniRoute e chave

Inicie Ollama e OmniRoute pelos meios já configurados. O endpoint é fixo:
`http://localhost:20128/v1/chat/completions`, combo `local-coding`. Não há instalação
automática, leitura de credenciais das assinaturas, proxy de ambiente ou fallback pago.
Redirecionamentos HTTP são recusados.

Para uma chamada mínima local explícita, em PowerShell 7:

```powershell
try {
    $env:CENTRAL_IA_OMNIROUTE_KEY = Read-Host 'Chave de cliente existente do OmniRoute' -MaskInput
    .venv/Scripts/python.exe -m central_ia check --live
} finally {
    Remove-Item Env:CENTRAL_IA_OMNIROUTE_KEY -ErrorAction SilentlyContinue
}
```

Insira a chave existente no terminal; não a envie no chat, em comandos literais ou arquivos.
Esse comando faz provas mínimas de Codex, Claude, Gemini e executor local; não executa a tarefa
completa nem a prova do verificador. Gemini continua bloqueado e o retorno agregado é 2.
Para executar a demonstração, mantenha a variável disponível também durante `run`/`resume`
dentro do mesmo bloco `try`, depois das provas individuais.

## Condições para ativar a prova real

1. Regenerar a chave OmniRoute exposta no chat, conforme registro do Claude, e usar
   a substituta somente no ambiente. Nenhuma rotação foi feita nesta avaliação documental.
2. Concluir a prova mínima do Gemini após o operador confirmar confiança na pasta
   sintética pela CLI oficial. `--approval-mode plan` isolado não equivale a isolamento.
   Atualização: o usuário tentou e recebeu recusa de login por cliente não mais suportado,
   com indicação de migração pelo serviço. Confiança da pasta não resolve essa recusa;
   manter desabilitado, sem exigir assinatura, migração ou novas tentativas neste marco.
3. Expandir evidência de falhas reais das CLIs. `usage limit` do Codex já foi observado
   e normalizado como `limited`; outros sinais continuam sem prova real.
4. Concluir a revisão independente do delta Codex: a tentativa desta sessão foi
   interrompida pelo limite de uso do modelo revisor, sem veredito.

O transporte Windows cria o processo suspenso, associa-o ao Job Object e só então o
inicia. Há limite combinado de stdout/stderr de 256 KiB, prazo de até 300 s e confirmação
do encerramento da árvore. O ambiente herdado é restrito; credenciais API não são
repassadas. Saídas brutas ficam apenas em memória. O Job Object controla recursos e
ciclo de vida; não é uma sandbox de arquivos. A redução de ferramentas depende das
flags e da versão oficial fixada. Políticas gerenciadas detectadas impedem a chamada.

### Gemini: aprovação da pasta e configuração restrita

O transporte usa a CLI 0.64.0 instalada e OAuth pessoal da própria ferramenta. O
pré-voo aceita somente configuração pessoal mínima de autenticação, recusa políticas
gerenciadas e arquivos `.env` locais ou da pasta pessoal sem ler seu conteúdo. Na pasta
sintética, gera `.gemini/settings.json` com hooks/telemetria desativados e nenhuma
ferramenta nativa, além de política global `deny` para todos os tools. Extensões são
desativadas por `--extensions none`; MCP não é habilitado. Versão e configuração são
revalidadas por chamada; uso de ferramenta observado exige atenção, sem fallback.

A prova inicial encontrou o código oficial 55 (`workspace_untrusted`), normalizado
como `permission_denied`. O operador precisa aprovar só essa pasta na interface oficial:

```powershell
Set-Location C:\dev\central-ia\.central-ia\cli-probes\gemini
gemini.cmd --extensions none --policy responses-only.toml
# Confirmar a confiança nessa pasta na interface oficial; depois sair com /quit.
```

Depois, na raiz do repositório, executar `check --live --agent gemini`. Não usar
`--skip-trust`, YOLO ou alteração manual de `trustedFolders.json`. A prova grava somente
hashes de Node, entrypoint/chunks JavaScript, argumentos e transporte, com timestamp.
Alterar um chunk ou configuração do transporte invalida a prova. Somente uma resposta
sintética válida permite habilitar Gemini em `run`/`resume`.

O histórico nativo da CLI Gemini permanece sob controle da ferramenta oficial; este
adaptador não o lê ou retoma, nem transporta pensamentos para o checkpoint. As saídas
brutas capturadas pelo controlador ficam somente em memória. Usar exclusivamente a
demonstração sintética. A tentativa de fornecer configurações como system settings foi
descartada porque a CLI as ignorou por permissões nativas; não houve alteração de ACL
nem contorno desse mecanismo.

O verificador usa o daemon local Docker Desktop e uma imagem já instalada, fixada por
SHA-256, sem pull. Não monta banco, credenciais ou checkout inteiro. A proposta fica
limitada a `normalize_spaces(text: str) -> str`, sem imports/I/O/introspecção ou execução
no topo. Essa restrição sintática impede falsificar o relatório do wrapper da demonstração;
não constitui suporte a Python arbitrário. Contêiner pendente fica registrado antes de
`create`; identidade e remoção são reconciliadas antes de nova verificação. A prova é
invalidada quando mudam verificador, wrapper ou teste protegido.

O checkpoint comum transporta objetivo, arquivos e hashes, decisões, etapa, resultados de
verificação e próxima ação; o prompt inclui o conteúdo atual autorizado, versão anterior
da última aplicação, findings da revisão e sumário correlacionado de até vinte mensagens.
O contexto composto tem limite de 256 KiB; envelopes continuam limitados a 64 KiB. IDs nativos de
sessão não são necessários à passagem e não há transferência de raciocínio privado.

## Auditoria focada das regras e skills

`rules_manifest()` fornece explicitamente `AGENTS.md`, `secure-coding`, `code-review` e
`task-handoff`, com SHA-256 de cada conteúdo. O manifesto fica no contexto persistido da
tarefa. Isso comprova fornecimento, sem alegar instalação global ou obediência do modelo.

- `secure-coding` é checklist útil, mas não implementa isolamento nem detecção completa.
- `code-review` exige revisão de diff por outro modelo; o controlador exige identidade
  de revisor diferente do coordenador/executor, e fornece versões anterior/atual e checks. A avaliação
  semântica da qualidade da revisão só será possível na prova real.
- `task-handoff` estrutura o handoff humano; o checkpoint de máquina tem esquema próprio.
  Regras de resposta estruturada do papel prevalecem sobre sugestões de escrita de arquivos.

Nenhuma dessas skills foi alterada, distribuída globalmente ou declarada validada por
skill-creator. A triagem de conteúdo bloqueia CPF/CNPJ, e-mail, padrões conhecidos de
credenciais e a chave local em uso antes de persistir/enviar. Ela não detecta todos os
nomes, dados pessoais ou segredos; a demonstração deve continuar exclusivamente sintética.

## Verificação reproduzível

```powershell
# Neste sandbox, TEMP do Windows não permite os.replace; usar a raiz gravável ignorada.
New-Item -ItemType Directory -Force .central-ia/test-tmp | Out-Null
$env:TMP = (Resolve-Path .central-ia/test-tmp).Path
$env:TEMP = $env:TMP
.venv/Scripts/python.exe -m unittest discover -s tests -v
ruff check central_ia tests examples
ruff check
.venv/Scripts/pre-commit.exe run --all-files
```

Os testes falsos exercitam o controlador e o SQLite reais. Testes Windows também usam
processos sintéticos reais para limites, timeout e encerramento de descendentes. A prova
Docker usa fixture confiável para verificar restrições de rede, escrita e privilégios.
Uma proposta real do executor local também passou no verificador na tarefa registrada acima.
O teste de symlink tem skip explícito quando falta privilégio Windows. A rejeição de
reparse point é exercitada por atributo sintético; junction real ainda exige prova.
Falhas anteriores em `bench-local/` são relatadas separadamente e não corrigidas aqui.

Verificação atual deve ser registrada no HANDOFF após executar os comandos acima.
Ruff global reportou 365 diagnósticos anteriores em `bench-local/`. Pytest não está instalado na venv;
não foi instalado apenas para repetir unittest. Revisão independente por gpt-6-astra
reproduziu quatro problemas, corrigidos com regressões RED→GREEN: conteúdo Unicode
escapado, edição durante geração/revisão e findings no limite de tamanho. A ausência
de versões anteriores no prompt também foi corrigida e testada. A revisão seguinte
encontrou problemas na limpeza excepcional Windows e na sandbox (relatório forjado,
create incerto, remoção incerta), corrigidos com regressões automatizadas.

## Pesquisa de ferramentas e próximos critérios

A conversa (conversa externa)
foi lida em 16/10/2026 pelo navegador integrado após login do usuário. A leitura pelo
app retornava somente referência interna. A pesquisa recomenda contexto seletivo,
checkpoints, orçamento por tarefa, verificações determinísticas e medição de custo por
resultado. Abaixo está a avaliação dessas ideias frente ao marco aprovado; não é uma
validação atual das versões ou capacidades de todos os produtos citados na conversa.

Priorizar antes de instalar novas ferramentas:

- Medir tamanho dos prompts e chamadas por etapa para localizar desperdício; o limite
  atual de dez chamadas não mede tokens nem gasto monetário.
- Usar os checkpoints e resumos limitados existentes para retomada, evitando reenviar
  histórico inteiro; manter requisitos, diff e resultados necessários à revisão.
- Manter verificações determinísticas no controlador e pre-commit. Hooks de terceiros
  nas CLIs exigem auditoria e invalidariam a suposição atual de resposta sem ferramentas.
- Testar uma melhoria por vez com a mesma tarefa sintética e comparar custo, falhas e
  qualidade da revisão antes de ampliar agentes ou instalar outra plataforma.

Esses itens são propostas para avaliação posterior, sem novas dependências ou mudança
do escopo aprovado neste commit.

| Ideia da pesquisa | Decisão para a Central |
| --- | --- |
| Langfuse e orçamento por tarefa | Começar com métricas locais sanitizadas de chamadas, tamanho, latência e resultado; avaliar plataforma só depois de medir necessidade |
| Serena e Context7 | Avaliar recuperação por símbolos e documentação sob demanda na próxima etapa; não adicionar MCP aos agentes de resposta restrita |
| Promptfoo e comparação de modelos | Reaproveitar a mesma tarefa, testes protegidos e falhas simuladas para comparar qualidade e custo por tarefa concluída |
| Skills carregadas seletivamente | Evitar biblioteca nova agora; auditar redundância nas três skills existentes e preservar regras obrigatórias e proveniência por hash |
| Hooks de qualidade e segurança | Reaproveitar pre-commit/controlador; não habilitar hooks herdados das CLIs sem nova auditoria |
| LiteLLM, Redis e Qdrant | Adiar: a conversa pressupunha LiteLLM na porta 4000, mas o projeto atual usa OmniRoute na 20128 e SQLite; não substituir a infraestrutura neste marco |
| Vários subagentes especializados | Manter um coordenador, um executor e revisão independente; ampliar apenas com benefício medido |

Valores ilustrativos de tokens da pesquisa não foram adotados como limites comprovados.
Cache de respostas também fica adiado: código e revisões dependem dos hashes dos arquivos
e das regras atuais, e reaproveitamento sem essa identidade pode aprovar contexto obsoleto.

## Referências oficiais consultadas

- [Codex: modo não interativo](https://developers.openai.com/codex/noninteractive)
- [Codex: segurança](https://developers.openai.com/codex/security)
- [Claude Code: referência da CLI](https://code.claude.com/docs/en/cli-reference)
- [Gemini CLI: headless](https://geminicli.com/docs/cli/headless/)
- [Gemini CLI: políticas](https://geminicli.com/docs/reference/policy-engine/)

Ajuda instalada e documentação orientam os argumentos; não comprovam autenticação,
contrato de uso, cota ou funcionamento integrado nesta máquina.
