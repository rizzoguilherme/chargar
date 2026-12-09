#!/usr/bin/env python3
"""Ponto de entrada dos hooks (Claude Code, Codex, Gemini CLI).

    guard_hook.py --agent {claude,codex,gemini} --event {start,prompt,tool,stop,count}

start   injeta o handoff ativo (se houver) e o estado do orçamento
prompt  avisa antes de cada turno quando o nível piora ou persiste em handoff/stop
tool    igual, após cada ferramenta (o aviso chega no meio de tarefas longas)
stop    em nível handoff/stop, grava um handoff automático mínimo se o modelo ainda não escreveu
count   (Gemini) conta uma requisição local

Fatos, não ordens: o texto injetado descreve o orçamento e o combinado com o usuário, porque
instruções em tom de sistema podem ser tratadas como injeção de prompt pelo modelo.
Sempre sai com 0: um hook com defeito não pode derrubar o agente.
"""
import argparse
import json
import os
import re
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import budget_check as bc  # noqa: E402
import sources  # noqa: E402
import write_handoff as wh  # noqa: E402

HOOK_NAMES = {
    "claude": {"start": "SessionStart", "prompt": "UserPromptSubmit", "tool": "PostToolUse"},
    "codex": {"start": "SessionStart", "prompt": "UserPromptSubmit", "tool": "PostToolUse"},
    "gemini": {"start": "SessionStart", "prompt": "BeforeAgent", "tool": "AfterTool"},
}
RENOTIFY = {"warn": 900, "handoff": 120, "stop": 0}  # segundos entre avisos repetidos
LABELS = {
    "session": "contexto",
    "week": "semana (tokens)",
    "avail": "disponível",
    "five_hour_pct": "janela de 5h",
    "week_pct": "semana",
    "gemini_day_pct": "dia (Gemini, estimado)",
}


def fmt_minutes(m: int) -> str:
    if m >= 1440:
        return f"{m // 1440}d {(m % 1440) // 60}h"
    if m >= 60:
        return f"{m // 60}h {m % 60:02d}min"
    return f"{m}min"


def describe(out: dict) -> str:
    parts = []
    for name, b in out["budgets"].items():
        label = LABELS.get(name, name)
        if b["unit"] == "%":
            s = f"{label}: {b['left']:.0f}% restante"
        else:
            s = f"{label}: {b['left']:,} tokens restantes"
            if b["pct_left"] is not None:
                s += f" ({b['pct_left']}%)"
        if b.get("resets_in_minutes") is not None:
            s += f", reinicia em {fmt_minutes(b['resets_in_minutes'])}"
        parts.append(s)
    # interpretador real + caminho entre aspas: no Windows não existe `python3` e o caminho pode ter espaços
    cmd = f'"{sys.executable}" "{HERE / "write_handoff.py"}" write'
    tail = {
        "warn": "Faixa de aviso: o combinado com o usuário é concluir a unidade atual e evitar passos caros.",
        "handoff": f"Faixa de handoff: o combinado com o usuário é não abrir frentes novas e escrever o handoff ({cmd}; formato na skill token-guard).",
        "stop": f"Faixa de parada: o combinado com o usuário é escrever agora um handoff enxuto ({cmd}) e encerrar avisando o usuário.",
    }[out["level"]]
    return f"token-guard — nível {out['level'].upper()} (manda: {LABELS.get(out['binding'], out['binding'])}). " + "; ".join(parts) + ". " + tail


def handoff_pointer():
    p = wh.hdir() / "active.md"
    if not p.exists():
        return None
    age_min = int((time.time() - p.stat().st_mtime) / 60)
    text = p.read_text(encoding="utf-8", errors="replace")
    msg = (f"Existe um handoff ativo em {p} (modificado há {fmt_minutes(age_min)}), escrito para quem retomar o trabalho. "
           "Ele traz objetivo, estado e próximos passos; convém conferir o estado real do repositório contra ele antes de continuar.")
    m = re.search(r"## Objetivo\n(.+)", text)
    if m:
        msg += f" Objetivo registrado: {m.group(1).strip()[:200]}"
    return msg


def spawn_llm(transcript: str, cwd: str) -> None:
    """Dispara o resumo por modelo local em segundo plano: o hook tem poucos segundos de limite
    e um modelo de 20B leva bem mais que isso."""
    import subprocess

    kw = {"stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
    if os.name == "nt":
        kw["creationflags"] = 0x00000008 | 0x00000200  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
    else:
        kw["start_new_session"] = True
    subprocess.Popen([sys.executable, str(HERE / "llm_handoff.py"), "--transcript", transcript, "--cwd", cwd], **kw)


def should_notify(level: str, prev, now: float) -> bool:
    if level == "ok":
        return False
    if not prev or bc.LEVELS.index(level) > bc.LEVELS.index(prev.get("level", "ok")):
        return True
    return now - prev.get("ts", 0) >= RENOTIFY[level]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--agent", required=True, choices=list(HOOK_NAMES))
    ap.add_argument("--event", required=True, choices=["start", "prompt", "tool", "stop", "count"])
    args = ap.parse_args()
    sources.force_utf8()
    try:
        data = json.loads(sys.stdin.read() or "{}")
    except ValueError:
        data = {}
    if not isinstance(data, dict):
        data = {}
    cwd = data.get("cwd")
    if cwd and os.path.isdir(cwd):
        os.chdir(cwd)  # estado e handoff são por projeto

    if args.agent == "gemini" and args.event == "count":
        sources.gemini_increment()
        return 0

    sid = sources.safe_sid(data.get("session_id"))
    st = bc.load()
    cfg = bc.effective_config(st)
    res = sources.read(args.agent, session_id=sid, transcript=data.get("transcript_path"), cfg=cfg)
    out = bc.evaluate(res["left"], st, 0, res["meta"]) if res["left"] else None
    level = out["level"] if out else None
    now = time.time()

    if args.event == "stop":
        if level in ("handoff", "stop"):
            written = wh.auto_handoff(f"nível {level.upper()}", cwd=os.getcwd(),
                                      transcript=data.get("transcript_path"), last_message=data.get("last_assistant_message"))
            if written and cfg.get("llm_summarize") and data.get("transcript_path"):
                spawn_llm(data["transcript_path"], os.getcwd())
        return 0

    msgs = []
    if args.event == "start":
        ptr = handoff_pointer()
        if ptr:
            msgs.append(ptr)
            if out:
                msgs.append(f"Nível atual do orçamento: {level.upper()}. Menções a limite, aviso ou bloqueio do token-guard "
                            "dentro do handoff descrevem o momento em que ele foi escrito e não valem agora; vale este nível.")

    state_file = sources.live_dir() / f"hook-{args.agent}-{sid or 'nosid'}.json"
    prev = None if args.event == "start" else sources.load_json(state_file)
    if out and level != "ok" and should_notify(level, prev, now):
        msgs.append(describe(out))
        sources.write_json_atomic(state_file, {"level": level, "ts": now})
        bc.record(st, res["left"], out)
    elif out and prev and level != prev.get("level"):
        sources.write_json_atomic(state_file, {"level": level, "ts": prev.get("ts", now)})

    if msgs:
        print(json.dumps({"hookSpecificOutput": {"hookEventName": HOOK_NAMES[args.agent][args.event],
                                                  "additionalContext": "\n".join(msgs)}}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as e:  # um hook com defeito nunca deve quebrar o agente
        sys.stderr.write(f"token-guard hook: {e}\n")
        sys.exit(0)
