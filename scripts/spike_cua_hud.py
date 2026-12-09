"""Spike da HUD com tela ao vivo: mede o `cua-driver` e a latência da voz (descartável).

Uso (PowerShell, daemon do spike ligado com `serve --socket`):
    python scripts/spike_cua_hud.py janelas <app>
    python scripts/spike_cua_hud.py fps <pid> <window_id> [n]
    python scripts/spike_cua_hud.py voz <url> <token-arquivo> [rodadas]
Nada é gravado em disco além do que o comando pede; quadros não são logados.
"""

# ruff: noqa: T201
from __future__ import annotations

import json
import os
import statistics
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

DRIVER = (
    Path(os.environ["LOCALAPPDATA"])
    / "Programs/OpenBot/resources/cua-driver/win32/x64/cua-driver.exe"
)
SOCKET = os.environ.get("SPIKE_SOCKET", r"\\.\pipe\chargar-spike")


def chamar(tool: str, args: dict | None = None, *, timeout: float = 20.0) -> dict:
    """Executa `cua-driver call <tool> <json>` no daemon do spike e devolve o JSON da resposta."""
    cmd = [str(DRIVER), "call", "--socket", SOCKET, tool, json.dumps(args or {})]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, check=False)  # noqa: S603
    if proc.returncode != 0:
        raise OSError(f"{tool} falhou: {proc.stderr.strip()[:200]}")
    try:
        return json.loads(proc.stdout)
    except json.JSONDecodeError:
        return {"texto": proc.stdout}


def fps(pid: int, window_id: int, n: int = 20) -> float:
    """Quadros por segundo de `get_window_state` só com screenshot (caminho de espelho)."""
    args = {
        "pid": pid,
        "window_id": window_id,
        "include_accessibility_tree": False,
        "max_image_dimension": 1280,
    }
    inicio = time.perf_counter()
    for _ in range(n):
        chamar("get_window_state", args)
    return n / (time.perf_counter() - inicio)


def voz(url: str, token_arquivo: str, texto: str, rodadas: int) -> list[float]:
    """Tempos (s) de `POST /voz`; o texto é inofensivo e o token nunca é impresso."""
    token = Path(token_arquivo).read_text(encoding="utf-8").strip()
    tempos = []
    for _ in range(rodadas):
        req = urllib.request.Request(  # noqa: S310 - URL local/Tailscale do dono
            url,
            data=json.dumps({"text": texto}).encode(),
            headers={"Content-Type": "application/json", "Authorization": f"Bearer {token}"},
            method="POST",
        )
        t0 = time.perf_counter()
        with urllib.request.urlopen(req, timeout=120) as resp:  # noqa: S310
            resp.read()
        tempos.append(time.perf_counter() - t0)
    return tempos


def main(argv: list[str]) -> int:
    """Despacha o subcomando e imprime números."""
    if not argv:
        print(__doc__)
        return 2
    if argv[0] == "janelas":
        print(
            json.dumps(
                chamar("list_windows", {"app": argv[1], "on_screen_only": True}), ensure_ascii=False
            )[:2000]
        )
    elif argv[0] == "fps":
        print(
            f"{fps(int(argv[1]), int(argv[2]), int(argv[3]) if len(argv) > 3 else 20):.2f} quadros/s"
        )
    elif argv[0] == "voz":
        t = voz(argv[1], argv[2], "Responda apenas: ok.", int(argv[3]) if len(argv) > 3 else 5)
        print(
            f"mediana {statistics.median(t):.2f}s  min {min(t):.2f}s  max {max(t):.2f}s  n={len(t)}"
        )
    else:
        print(__doc__)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
