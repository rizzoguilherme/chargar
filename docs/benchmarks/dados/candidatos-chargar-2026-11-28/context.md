# Dados brutos — Benchmark de candidatos Chargar (28/11/2026)

Saídas JSON brutas de `scripts/bench_candidatos_chargar.py` (`--repeticoes 2`, 8 cenários = 16 execuções por arquivo) sobre `MockCentralTools`.

- **Hardware:** Ryzen 7 9700X, RTX 5060 Ti 16 GB, 32 GB DDR5-6000, Windows 11 + WSL2 Ubuntu (`llama.cpp b12233`, CUDA 13.5).
- **Rodada 1 (`ctx=65536`, `cache-type-k/v=q8_0`, `n_slots=4`, `flash-attn=on`, `jinja=true`, `enable_thinking=false`):**
  - `bench-gemma-64k.json` (`gemma-4-26B-A4B-it-UD-Q4_K_M`, `n-cpu-moe=10`)
  - `bench-bonsai-2.5.json` (`Ternary-Bonsai-2.5-27B-Q2_0-mtp`)
  - `bench-hermes-4-14b.json` (`NousResearch_Hermes-4-14B-Q4_K_M`, descartado)
  - `bench-qwen3.5-9b.json` (`Huihui-Qwen3.5-9B-abliterated.Q6_K`)
- **Rodada 2 (`ctx=32768`, `cache-type-k/v=q4_0`, `parallel=1`, `flash-attn=on`, `jinja=true`, `enable_thinking=false`):**
  - `bench-qwen3.5-9b-q4-v2.json` (`Huihui-Qwen3.5-9B-abliterated.Q4_K_M`, descartado)
  - `bench-qwen3.5-9b-q6-v2.json` (`Huihui-Qwen3.5-9B-abliterated.Q6_K`)
  - `bench-bonsai-2.5-v2.json` (`Ternary-Bonsai-2.5-27B-Q2_0-mtp`)

---
Mudou, criou ou moveu arquivo aqui? Atualize este `context.md` no mesmo commit.
