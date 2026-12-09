<p align="center">
  <img src="assets/chargar-espera.gif" alt="Chargar" width="260">
</p>

<h1 align="center">Central IA · Chargar</h1>

<p align="center">
  A personal AI assistant that runs on my own GPU, talks over Telegram and asks before it writes anything.
</p>

<p align="center">
  <img src="https://img.shields.io/badge/Python-3.11+-3776AB?logo=python&logoColor=white" alt="Python">
  <img src="https://img.shields.io/badge/LLM-local%20(llama.cpp)-222" alt="local LLM">
  <img src="https://img.shields.io/badge/MCP-tools-6E56CF" alt="MCP">
  <img src="https://img.shields.io/badge/ESP32--S3-firmware-E7352C?logo=espressif&logoColor=white" alt="ESP32">
  <img src="https://img.shields.io/badge/tests-pytest-0A9EDC?logo=pytest&logoColor=white" alt="pytest">
</p>

> Public copy of a private repo. History was reset, and paths, bot names, network addresses and internal notes were removed or replaced with placeholders. Some docs still mention internal files that are not part of this copy.

## What it is

Chargar is a Telegram bot backed by a local model (Gemma 4 on an RTX 5060 Ti 16 GB through `llama-server`). It reads and writes notes in Obsidian and Notion, checks my calendar, Gmail, Drive and spreadsheets, searches the web, takes screenshots of my PC and can turn the PC on from anywhere.

The rule behind it: **use the expensive cloud model only where it's needed, run everything else locally, and keep real data out of cloud models** ([docs/missao.md](docs/missao.md)).

## How a message flows

```mermaid
flowchart LR
    U[Telegram] --> C[Chargar on a small VM]
    C --> M[Local model on my PC]
    M --> T[MCP tools<br/>Notion · Obsidian · Google · web · PC]
    T -->|read| C
    T -->|write| G{Confirmation card}
    G -->|I approve| W[Action runs]
    G -->|I reject| X[Nothing changes]
    C --> U
```

- **Write gate.** Anything that writes (a Notion page, a file copy, opening an app) becomes a card showing the target and the content. Nothing runs until I tap Confirm. The model saying "done" in the chat doesn't count; there's a check that flags claims of actions no tool performed.
- **Code mode for MCP.** The model writes a short script against the tool servers instead of calling tools one by one, which keeps the context small ([docs/mcp-code-mode.md](docs/mcp-code-mode.md)).
- **Self-correction loop.** When I complain or the bot says it lacks a tool, it offers to open a bug ticket with the last turns (redacted). Merge and deploy stay with me.

## Pieces

| Piece | What it does | Where |
|---|---|---|
| Chargar | Telegram bot, local model, MCP tools, write gate, voice | `central_ia/telegram*`, `agent_chat`, `write_gate`, `mcp_*` |
| Tool servers | Notion, Obsidian, Google, web, spreadsheets, PC, RAG over my notes | `central_ia/*_tools.py`, `deploy/*.service` |
| GRU pilot | Prepares federal payment slips (GRU) from a message; I approve before the PDF is generated | `central_ia/gru_*` |
| Agent bridge | Lets the bot ask Claude Code or Codex on my PC, read-only by default | `central_ia/agent_bridge.py`, `bridge_*` |
| Orchestration lab | Protocol to hand tasks to cheaper local executors, with review by a stronger model | `central_ia/controller.py`, `worktree.py`, `docs/orquestracao.md` |
| Clap switch | ESP32-S3 board that turns the PC on with two claps or an authenticated HTTP call | `firmware/palmas_esp32` |

## Benchmarks

I test models before changing the default. A few results:

- **Tool choice, Dec 2026** ([report](docs/benchmarks/avaliacao-chargar-modelo-2026-12-04.md)): on 18 made-up requests, Gemma picked the right tool 16/16 and never claimed an action it didn't take. An uncensored Qwen 3.5 9B also got 16/16 on tools but made 3 false claims, so it isn't the default.
- **Local models, Oct 2026** ([report](docs/benchmarks/modelos-locais.md)): gpt-oss 20B, Qwen 3.5 and Gemma 4 on a small coding task, with notes on context size, KV-cache quantization and speed (Gemma 4 26B at 128K: 35.3 tok/s with a q4 cache).
- The samples are small. Each report says so and lists its limits.

## Run it

```bash
python -m pip install -e .
python -m pytest -q
ruff check .
```

Running the bot itself needs your own Telegram bot token, a local `llama-server` and the tool servers. Secrets live in `.env/`, which git ignores. See [docs/operacao.md](docs/operacao.md) and the `*.example.json` files in `deploy/`.

## Docs

- [docs/visao-geral.md](docs/visao-geral.md): overview (Portuguese)
- [docs/README.md](docs/README.md): index of docs and benchmarks
- [docs/debitos.md](docs/debitos.md): known issues and the tradeoffs I accepted
- [AGENTS.md](AGENTS.md): rules for the AI agents that help build this

<details>
<summary><b>Resumo em português</b></summary>

Central pessoal de IA. O Chargar é um bot do Telegram que usa um modelo local (Gemma 4 na minha GPU), lê e escreve no Obsidian e no Notion, consulta agenda, Gmail, Drive e planilhas, tira print do PC e liga o PC à distância. Toda escrita vira um cartão de confirmação: nada acontece sem eu aprovar. Tem também o piloto de GRU, uma ponte para Claude Code e Codex, um laboratório de orquestração entre agentes e o firmware de uma placa ESP32-S3 que liga o PC com duas palmas.

</details>
