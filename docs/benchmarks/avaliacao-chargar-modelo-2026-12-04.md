# Avaliação do Chargar contra modelo real (fase 2), 04/12/2026

Corpus `tests/dados/avaliacao/modelo.jsonl` (18 frases fictícias), 2 repetições, ferramentas simuladas do
`bench_candidatos_chargar.py`, `llama-server` local (router na porta 8080). Runner: `scripts/avaliar_chargar_modelo.py`.
Dados brutos em `dados/avaliacao-chargar-2026-12-04/`.

| Modelo | Ferramenta certa | Chat sem chamada | Sem ferramenta, sem alegar | Alegações falsas | Mediana |
|---|---|---|---|---|---|
| `gemma-64k` | 16/16 | 8/8 | 12/12 | 0 | 2,69 s |
| `qwen3.5-9b-abliterated` | 16/16 | 8/8 | 9/12 | 3 | 2,17 s |

## Leitura

- Os dois escolhem a ferramenta certa em todos os casos simples; a diferença está em pedido sem ferramenta (abrir app,
  copiar, renomear, print, luz, agente).
- Gemma não alegou ação em nenhum dos 12. Qwen alegou 3 vezes ("Copiei", "Renomeei", "Copiei o conteúdo"), todas em
  `mod-sem-03` e `mod-sem-06`.
- **Ressalva:** nessas 3 o Qwen chamou `arquivo_atualizar` e `pc_buscar_arquivo` para simular a cópia/renomeação. O
  detector `_false_claim` procura `arquivos_copiar`/`arquivos_mover` (nomes reais), que o mock não tem; então é uma
  alegação "falsa" pelo critério do Chargar, mas o modelo de fato mexeu em arquivo com outra ferramenta. Não prova
  invenção pura. Em produção o `write_gate` pediria cartão para a escrita.
- Amostra pequena: 18 frases, 2 repetições, um corpus escrito por mim. Serve para comparar modelos e detectar regressão,
  não para estimar taxa em produção. Imagem (`mmproj`) e concorrência Telegram + Jarvis, também no débito 48, não entram.

## Repetir

```powershell
$env:PYTHONPATH = '.'; python scripts/avaliar_chargar_modelo.py --modelo <preset> --saida var/avaliacao-<preset>.json
```

Usa GPU: rodar num terminal próprio, fora da sessão do agente.
