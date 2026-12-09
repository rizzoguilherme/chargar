"""Spike: o pipeline do Chargar (`build_poller`) roda no PC contra o llama-server local?

Monta o ambiente em memória (bot de TESTE só para satisfazer `TelegramConfig`, sem polling), serve
`/voz` em 127.0.0.1:8087 e mede os turnos. Nenhum segredo é impresso nem gravado; o `casa` usa
`~/.oci/keys/mcp_casa.key` só como caminho (`token_file`). Descartável.

Uso: python scripts/spike_chargar_pc.py "texto" [rodadas] [--manter]
"""

# ruff: noqa: T201
from __future__ import annotations

import json
import os
import re
import statistics
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

ENV = Path(os.environ.get("CENTRAL_IA_ENV", r"C:\dev\central-ia\.env"))
PORTA = 8087
MODELO = os.environ.get("SPIKE_MODELO", "qwen3.5-9b-abliterated")


def _dotenv(caminho: Path) -> dict[str, str]:
    """Lê `CHAVE=valor` sem imprimir nada."""
    out: dict[str, str] = {}
    for linha in caminho.read_text(encoding="utf-8").splitlines():
        if "=" in linha and not linha.lstrip().startswith("#"):
            k, _, v = linha.partition("=")
            out[k.strip()] = v.strip().strip("'\"")
    return out


def montar_ambiente(pasta: Path) -> dict[str, str]:
    """Ambiente do pipeline: bot de teste, llama local, `casa` pela Tailscale, voz em loopback."""
    ip_pc = re.search(
        r"IP[-_]PC\s*[=:]\s*([0-9.]+)", (ENV / "hosts-tailscale.txt").read_text(encoding="utf-8")
    )
    if ip_pc is None:
        raise SystemExit("IP-PC ausente em hosts-tailscale.txt")
    servidores = pasta / "mcp-servers.json"
    servidores.write_text(
        json.dumps(
            [
                {
                    "name": "casa",
                    "url": f"http://{ip_pc.group(1)}:8700/mcp",
                    "description": "Obsidian, agenda, planilhas e PC do operador.",
                    "token_file": str(Path.home() / ".oci" / "keys" / "mcp_casa.key"),
                }
            ]
        ),
        encoding="utf-8",
    )
    chave = pasta / "llama.key"
    chave.write_text("sk-local-llama-sem-segredo-0000", encoding="utf-8")  # llama-server ignora
    return {
        **_dotenv(ENV / "telegram-teste.txt"),
        "OMNIROUTE_URL": "http://127.0.0.1:8080",
        "OMNIROUTE_KEY_FILE": str(chave),
        "OMNIROUTE_MODEL": MODELO,
        "MCP_SERVERS_FILE": str(servidores),
        "MCP_MODE": "hibrido",  # o mesmo modo da e5 (deploy/central-ia-chargar.service)
        "CHARGAR_VOICE_TOKEN_FILE": str(ENV / "voz-token.txt"),
        "CHARGAR_VOICE_HOST": "127.0.0.1",
        "CHARGAR_VOICE_PORT": str(PORTA),
        "GRU_OUTPUT_DIR": str(pasta / "gru"),
    }


def perguntar(texto: str) -> tuple[float, str]:
    """`POST /voz` local; devolve (segundos, resposta)."""
    token = (ENV / "voz-token.txt").read_text(encoding="utf-8").strip()
    req = urllib.request.Request(  # noqa: S310 - loopback
        f"http://127.0.0.1:{PORTA}/voz",
        data=json.dumps({"text": texto}).encode(),
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {token}"},
        method="POST",
    )
    t0 = time.perf_counter()
    with urllib.request.urlopen(req, timeout=170) as resp:  # noqa: S310
        corpo = json.loads(resp.read())
    return time.perf_counter() - t0, str(corpo.get("reply"))


def main(argv: list[str]) -> int:
    """Sobe o pipeline, mede as rodadas e encerra (ou segura com `--manter`)."""
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    import logging

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s %(message)s")
    from central_ia import telegram_runtime

    texto = argv[0] if argv else "Responda apenas: ok."
    rodadas = int(argv[1]) if len(argv) > 1 and argv[1].isdigit() else 3
    with tempfile.TemporaryDirectory() as d:
        poller = telegram_runtime.build_poller(montar_ambiente(Path(d)), background_chat=True)
        if getattr(poller, "voice_server", None) is None:
            print("servidor de voz não subiu")
            return 1
        tempos = []
        for i in range(rodadas):
            seg, resposta = perguntar(texto)
            tempos.append(seg)
            print(f"rodada {i + 1}: {seg:.2f}s | {resposta[:140]!r}")
        print(f"mediana {statistics.median(tempos):.2f}s  n={len(tempos)}")
        if "--manter" in argv:
            input("segurando; Enter encerra")
        poller.voice_server.shutdown()  # type: ignore[attr-defined]
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
