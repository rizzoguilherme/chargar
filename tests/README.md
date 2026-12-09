# Testes

Suíte pytest do pacote central_ia, scripts, piloto GRU e exemplos.

- test_<módulo>.py cobre os componentes homônimos.
- fakes.py contém dublês compartilhados entre testes.
- examples/bench_f3 e examples/tarefa_sintetica guardam testes e tarefas de referência.

Execute da raiz: python -m pytest -q.