# De onde tirar as leituras de orçamento (fontes manuais)

Primeiro tente a leitura automática (`budget_check.py check --auto ...`, ver `hooks-setup.md`). Este arquivo cobre o que fazer quando ela não existe ou falha.

A skill só é tão boa quanto os números que recebe. Use a primeira fonte disponível, nesta ordem. Os comandos mudam entre versões dos agentes: confirme com `/help` do seu agente antes de depender deles.

## 1. Contador exposto no próprio contexto
Alguns ambientes injetam uma linha como `<total_tokens>412000 tokens left</total_tokens>` no contexto. É a fonte mais barata: passe a linha inteira para `budget_check.py check --parse-line "..."`. Ela costuma refletir a sessão/janela, **não** a cota semanal.

## 2. Comandos de uso do agente
Procure o comando de uso/custo do seu agente. Exemplos (verifique na sua versão): Claude Code tem `/context` (janela de contexto) e `/usage` (uso e limites do plano); Codex CLI tem `/status`; Gemini CLI tem `/stats`. Copie o valor restante, ou calcule `total − usado`.

## 3. Painéis da conta
Cota semanal e orçamento de API costumam aparecer apenas no painel web do provedor (configurações de uso/faturamento). O agente não acessa isso sozinho: peça ao usuário o número restante e registre com `check --week-left` ou `--avail-left`.

## 4. Informado pelo usuário
Se nada acima existir, peça **uma vez**: "Quanto resta de cota hoje e na semana?". Registre o total com `set` e, a cada marco, subtraia a estimativa do consumo.

## 5. Estimativa quando só há o total
Aproximadamente 3,5–4 caracteres por token em português/inglês; código tende a consumir mais por caractere. Releituras de arquivos grandes e saídas longas de comandos são os maiores consumidores. Estime para cima.

## Quando o orçamento é desconhecido
Não invente leituras. Declare ao usuário que está sem medição e adote o modo conservador: escreva um handoff (mesmo curto) ao fim de cada marco concluído, para que uma interrupção nunca custe mais que um marco de trabalho.

## Automatizar (opcional)
Se o agente suportar hooks de fim de turno ou de uso de ferramenta, configure um que rode `budget_check.py check --parse-line ...` e injete o `level` de volta no contexto. Isso remove a dependência de o agente lembrar de checar.
