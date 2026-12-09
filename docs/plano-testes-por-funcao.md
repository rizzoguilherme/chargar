# Plano de testes por função e escolha automática de modelo

Rascunho de 2026-10-26. Hoje só código (benchmark de 8 tarefas), contexto longo (apenas gpt-oss) e busca (protótipo RAG) têm medição. O restante vem da pesquisa em [pesquisa-modelos/2026-10-26-candidatos.md](pesquisa-modelos/2026-10-26-candidatos.md), sem teste. Nada abaixo foi executado.

## Princípio

Cada função tem teste, métrica e candidatos próprios. O resultado de cada teste alimenta uma tabela única `função → modelos em ordem de preferência`, que o roteador da Central lê. A GPU (16 GB) comporta um modelo grande por vez; trocar de modelo tem custo e entra na decisão.

## Parte 1 — OCR e visão (primeira onda)

**Pergunta:** qual modelo lê telas, formulários e tabelas em português com campos exatos, sem inventar?

**Conjunto de teste (sintético, sem dado real do SIAFI/GRU):**

| Grupo | Conteúdo | Quantidade inicial |
| --- | --- | --- |
| A. Formulário | Tela fictícia no estilo PagTesouro, com CNPJ, datas, valores e códigos | 10 |
| B. Tabela | Tabelas com células mescladas, números com vírgula, totais | 8 |
| C. Texto corrido | Parágrafos com acentos, siglas e números | 6 |
| D. Degradação | Mesmas imagens com baixa resolução, rotação, modo escuro, ruído | 8 |

As imagens são geradas a partir de HTML (renderizado em PNG), então o gabarito é exato e conhecido.

**Métricas:** acerto exato por campo, taxa de erro de caracteres (CER), acerto por célula de tabela, campos inventados (alucinação), segundos por página, pico de VRAM.

**Candidatos (da pesquisa do Farol; compatibilidade com o llama.cpp b11881 não comprovada):**

| Modelo | Runtime sugerido | Observação |
| --- | --- | --- |
| GLM-OCR (0,9B) | Ollama `glm-ocr:q8_0` | Primeiro OCR a testar |
| Qwen3-VL-4B-Instruct | llama.cpp, GGUF oficial + mmproj | Interpretar telas, sem decidir ações |
| PaddleOCR-VL-1.6 (0,9B) | Ambiente isolado/WSL2 | Tabelas e layout; Windows trabalhoso |
| Modelos já em disco com visão (a verificar no card e no GGUF): Qwen3.5-4B, Gemma 4 26B, Qwen3.6-35B | llama.cpp com mmproj | Dá para reaproveitar um modelo geral se ele ler bem |

**Regra de segurança:** nenhum modelo de visão recebe autorização para clicar, preencher ou pagar. Só devolve texto e campos.

**Critério de decisão (sugerido, a validar):** adotar como padrão o menor modelo com ≥ 95% de acerto exato nos grupos A e B e zero campo inventado; os demais ficam como fallback.

**Ordem:** (1) montar o conjunto e o gabarito; (2) GLM-OCR; (3) Qwen3-VL-4B; (4) modelos gerais com visão; (5) PaddleOCR-VL se os anteriores ficarem abaixo do critério.

## Parte 2 — Escolha automática do modelo

**Objetivo:** o pedido chega e a Central escolhe o modelo, sem o operador indicar.

```
pedido ──► classificador de capacidade ──► tabela função→modelos ──► verifica GPU ──► executa
              │                                                         │
      1) regras determinísticas                               já carregado? usa.
      2) modelo pequeno só se ambíguo                         senão: troca (custo) ou fallback
```

**Passo 1 — regras determinísticas** (sem custo de modelo): imagem ou PDF anexado → visão/OCR; áudio → fala; pedido de busca em documentos → RAG; contexto estimado > 48K tokens → modelo de contexto longo; tarefa de editar código → executor de código.

**Passo 2 — classificador só quando a regra não decide:** um modelo pequeno (candidato: Qwen3.5-2B, a testar) devolve uma de poucas categorias fixas. Em caso de dúvida, cai no executor padrão.

**Tabela de roteamento (exemplo, a preencher com os resultados):**

| Função | Preferência 1 | Preferência 2 |
| --- | --- | --- |
| Código | gpt-oss-20b (83% no benchmark) | Qwen3.6-35B |
| Contexto longo | gpt-oss 128K, até ~100K | a testar |
| Visão/OCR | a definir pela Parte 1 | a definir |
| Resumo/título | a testar | gpt-oss já carregado |
| Busca | Qwen3-Embedding-0.6B (CPU) | — |

**Custo de troca:** carregar um modelo grande leva dezenas de segundos. A regra é preferir o modelo já residente quando a diferença de qualidade for pequena, e agrupar pedidos do mesmo tipo.

**Onde implementar:** o OmniRoute já tem combos (nomes de modelo que escolhem provedor). O roteador pode ser um módulo em `central_ia/` que traduz função em nome de combo. Para a troca sob demanda de modelos locais, existe a opção de um proxy de troca de modelos para llama.cpp (por exemplo o llama-swap); não foi avaliado aqui.

**Como testar o roteador:** 40 a 60 pedidos rotulados com a função esperada. Métricas: acerto da escolha, quantos pedidos exigiram troca de modelo, latência extra, e número de vezes que o classificador errou para o lado caro.

## Próximas ondas

1. Resumo e títulos (`small_model`): fidelidade e velocidade com Qwen3.5-2B/0,8B contra o gpt-oss residente.
2. Contexto longo para outros modelos: o teste dos códigos secretos nos finalistas de código.
3. Fala (Whisper turbo contra Qwen3-ASR), depois imagem (FLUX.2-klein, Z-Image), só se houver uso real.
4. Trabalho agêntico em repositório: 2 a 3 issues reais no melhor modelo, dentro do OpenCode.

## Primeiro resultado medido (27/10/2026)

Conjunto sintético completo (32 imagens, `scripts/gerar_conjunto_ocr.py`), modelo Qwen3.5-4B Q4_K_M com mmproj F16, na CPU (`-ngl 0 --no-mmproj-offload`, contexto 8192), raciocínio desligado, temperatura 0, uma passada. Executor `central_ia.ocr_run`, corretor `central_ia.ocr_eval`. 32 imagens em 497 s no total, 0 erros de execução.

| Grupo | Imagens | Itens | Exatos | Inventados | Acerto exato |
|---|---|---|---|---|---|
| A (formulários) | 10 | 70 | 70 | 4 | 100% |
| B (tabelas) | 8 | 220 | 220 | 0 | 100% |
| C (textos) | 6 | — | — | 0 | CER 0,0 |
| D (degradadas) | 8 | 152 | 149 | 4 | 98,0% |

Veredito do corretor: **REPROVADO**, e só pelo critério "sem campos inventados": o grupo A inventou 4 campos (o mesmo tipo de caso visto antes, um título lido como campo com valor vazio) e o grupo D também 4. Em acerto exato o modelo passa folgado (A e B em 100%).

Leitura do Claude (não verificada): o reprovado vem da regra de campos inventados, que pode ser rígida demais para títulos; a decisão de relaxá-la ou de pedir ao modelo para ignorar títulos é do operador. Limites: conjunto sintético (mais fácil que telas reais), uma passada, um só modelo, e nenhum outro modelo de visão foi testado (Qwen3.6 e Gemma 4 sem mmproj conferido).

## Limites deste plano

- Candidatos, memória e compatibilidade vêm da pesquisa, sem medição local.
- O critério de 95% é uma proposta, não uma regra validada.
- O conjunto sintético pode ser mais fácil que telas reais; por isso, ao final, validar com poucos exemplos reais já anonimizados, só se o operador autorizar.
