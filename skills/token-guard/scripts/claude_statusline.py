#!/usr/bin/env python3
"""Coletor para a status line do Claude Code.

O Claude Code passa à status line, via stdin, o contexto restante (`context_window`) e, para
assinantes Pro/Max, os limites da conta (`rate_limits.five_hour` / `.seven_day`). Os hooks não
recebem esses campos, então este script os grava em um snapshot que os hooks leem depois.

Uso em settings.json:  "statusLine": {"type": "command", "command": "python3 .../claude_statusline.py"}
Para manter a sua status line atual:  ... claude_statusline.py --chain "sua-linha-atual"

Nunca falha: qualquer erro cai em uma linha vazia, para não quebrar a interface.
"""
import argparse
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import json  # noqa: E402

import sources  # noqa: E402


def build_snapshot(d: dict) -> dict:
    cw = d.get("context_window") or {}
    size, rem = cw.get("context_window_size"), cw.get("remaining_percentage")
    tokens_left = int(size * rem / 100) if size and rem is not None else None
    rl = d.get("rate_limits") or {}
    return {
        "ts": time.time(),
        "session_id": d.get("session_id"),
        "context": {"tokens_left": tokens_left, "window": size, "pct_left": rem},
        "five_hour": rl.get("five_hour"),
        "seven_day": rl.get("seven_day"),
    }


def save_snapshot(snap: dict) -> None:
    live = sources.live_dir()
    sources.write_json_atomic(live / "claude-latest.json", snap)
    sid = sources.safe_sid(snap.get("session_id"))
    if sid:
        sources.write_json_atomic(live / f"claude-{sid}.json", snap)
    cutoff = time.time() - 7 * 86400  # poda sessões antigas
    for f in live.glob("claude-*.json"):
        try:
            if f.name != "claude-latest.json" and f.stat().st_mtime < cutoff:
                f.unlink()
        except OSError:
            pass


def status_text(snap: dict) -> str:
    parts = []
    pl = snap["context"].get("pct_left")
    if pl is not None:
        parts.append(f"ctx {100 - pl:.0f}%")
    for key, label in (("five_hour", "5h"), ("seven_day", "7d")):
        w = snap.get(key)
        if isinstance(w, dict) and w.get("used_percentage") is not None:
            parts.append(f"{label} {w['used_percentage']:.0f}%")
    try:
        import budget_check as bc

        res = sources.read_claude(snap.get("session_id"))
        if res["left"]:
            level = bc.evaluate(res["left"], bc.load(), 0, res["meta"])["level"]
            if level != "ok":
                parts.append(f"TG:{level.upper()}")
    except Exception:
        pass
    return " · ".join(parts)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--chain", help="comando da sua status line atual; a saída dele vem antes da nossa")
    args = ap.parse_args()
    sources.force_utf8()
    raw = sys.stdin.read()
    try:
        data = json.loads(raw)
    except ValueError:
        data = {}
    line = ""
    try:
        snap = build_snapshot(data)
        save_snapshot(snap)
        line = status_text(snap)
    except Exception:
        pass
    chained = ""
    if args.chain:
        try:
            r = subprocess.run(args.chain, input=raw, capture_output=True, text=True, shell=True, timeout=5)
            chained = r.stdout.strip()
        except Exception:
            pass
    print(" | ".join(x for x in (chained, line) if x))
    return 0


if __name__ == "__main__":
    sys.exit(main())
