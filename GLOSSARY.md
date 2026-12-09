# Central de IA: ciclo de autocorreção

Vocabulário do ciclo em que o Chargar relata um problema, um agente cloud o corrige em branch própria e o operador faz o merge.

## Language

**Chamado**:
Problema ou melhoria relatado pelo operador, ou item de `docs/debitos.md`, que entra na fila para ser corrigido sem a intervenção do operador.
_Avoid_: ticket, bug, tarefa

**Ciclo**:
Uma volta completa de corrigir, testar e revisar feita pelo agente sobre um Chamado. Um Chamado tem vários Ciclos até ficar pronto ou parar no teto.
_Avoid_: iteração, rodada, loop

**Runner**:
Executor local no PC que roda os testes com interface real contra o bot de teste e devolve só o resultado.
_Avoid_: robô de teste, testador

**Bot de teste**:
Bot do Telegram separado do @SeuBot de produção, usado só pelo Runner.
_Avoid_: bot de homologação, sandbox

**Pronto para merge**:
Estado do Chamado em que o PR tem CI verde, fumaça E2E aprovada (só confirma que o Bot de teste responde; não executa o código do PR) e revisão de outro modelo. Só o operador faz o merge na `main`.
_Avoid_: aprovado, concluído
