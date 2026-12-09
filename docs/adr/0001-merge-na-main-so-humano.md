# O merge na `main` é sempre do operador

O agente cloud do ciclo de autocorreção trabalha sozinho em branch própria: edita, testa, abre PR e itera sem pedir permissão. Ele nunca faz merge, deploy na e5 nem reinício do MCP do PC; o Chargar só diz "pronto para merge" e o operador decide. Alternativa rejeitada: merge automático com CI verde, porque o Gemma e os testes ainda afirmam sucesso que não houve e a `main` vai direto para produção.
