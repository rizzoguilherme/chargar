"""token-guard: leitores automáticos de orçamento (somente biblioteca padrão).

Cada leitor devolve {"left": {...}, "meta": {...}, "notes": [...]}.
Nomes de orçamento: "session"/"week"/"avail" são tokens; nomes terminados em "_pct" são
porcentagem restante (0-100). Nenhum leitor toca em credenciais nem chama rede.

Fontes:
- Claude Code: snapshot gravado por claude_statusline.py (a status line recebe `rate_limits` e
  `context_window` do próprio Claude Code).
- Codex: eventos `token_count` (com `rate_limits`) nos logs locais ~/.codex/sessions/**/rollout-*.jsonl.
- Gemini CLI: não há leitura de cota restante; contagem local de requisições feita pelo hook.
"""
import json
import os
import re
import sys
import tempfile
import time
from datetime import date, datetime
from pathlib import Path

STALE_SECONDS = 1800
_SAFE = re.compile(r"[^A-Za-z0-9_-]")


def force_utf8() -> None:
    """No Windows o stdin/stdout herdam a página de código local (cp1252) e corrompem JSON/acentos."""
    for s in (sys.stdin, sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass


def live_dir() -> Path:
    return Path(os.environ.get("TOKEN_GUARD_LIVE", str(Path.home() / ".token-guard" / "live")))


def safe_sid(sid):
    if not sid:
        return None
    return _SAFE.sub("", str(sid))[:80] or None


def load_json(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def write_json_atomic(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".tmp-", suffix=".json")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False)
    os.replace(tmp, path)


def _empty(*notes):
    return {"left": {}, "meta": {}, "notes": list(notes)}


# ---------------------------------------------------------------- Claude Code
def read_claude(session_id=None, now=None) -> dict:
    now = now or time.time()
    res = _empty()
    latest = load_json(live_dir() / "claude-latest.json")
    sid = safe_sid(session_id)
    mine = load_json(live_dir() / f"claude-{sid}.json") if sid else latest
    if not latest and not mine:
        return _empty("sem snapshot do Claude Code: configure claude_statusline.py como statusLine (references/hooks-setup.md)")
    if mine:
        age = now - mine.get("ts", 0)
        ctx = mine.get("context") or {}
        if age > STALE_SECONDS:
            res["notes"].append(f"contexto: leitura de {int(age // 60)} min atrás, ignorada")
        elif ctx.get("tokens_left") is not None:
            res["left"]["session"] = int(ctx["tokens_left"])
            res["meta"]["session"] = {"total": ctx.get("window")}
    if latest:
        age = now - latest.get("ts", 0)
        if age > STALE_SECONDS:
            res["notes"].append(f"limites da conta: leitura de {int(age // 60)} min atrás")
        for key, name in (("five_hour", "five_hour_pct"), ("seven_day", "week_pct")):
            w = latest.get(key)
            if not isinstance(w, dict) or w.get("used_percentage") is None:
                continue
            resets = w.get("resets_at")
            if resets and resets <= now:
                res["notes"].append(f"{key}: janela já reiniciada, sem leitura nova")
                continue
            res["left"][name] = round(100 - float(w["used_percentage"]), 1)
            if resets:
                res["meta"][name] = {"resets_at": resets}
        if not any(k in res["left"] for k in ("five_hour_pct", "week_pct")):
            res["notes"].append("rate_limits ausente: só existe para assinantes Pro/Max, depois da 1ª resposta da sessão")
    return res


# ---------------------------------------------------------------------- Codex
def _parse_ts(value, fallback):
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return fallback


def _last_token_event(path: Path, tail: int = 1_500_000):
    try:
        size = path.stat().st_size
        with open(path, "rb") as f:
            f.seek(max(0, size - tail))
            data = f.read()
    except OSError:
        return None
    for line in reversed(data.splitlines()):
        if b"token_count" not in line:
            continue
        try:
            ev = json.loads(line)
        except ValueError:
            continue
        p = ev.get("payload") or {}
        if p.get("type") == "token_count" and p.get("rate_limits"):
            return ev
    return None


def _recent_rollouts(home: Path, limit: int = 5) -> list:
    sess = home / "sessions"

    def subdirs(p: Path):
        if not p.is_dir():
            return []
        return sorted((d for d in p.iterdir() if d.is_dir() and d.name.isdigit()), reverse=True)

    found = []
    for y in subdirs(sess):
        for m in subdirs(y):
            for d in subdirs(m):
                found += sorted(d.glob("rollout-*.jsonl"), key=lambda f: f.stat().st_mtime, reverse=True)
                if len(found) >= limit:
                    return found[:limit]
    return found


def read_codex(transcript=None, codex_home=None, now=None) -> dict:
    now = now or time.time()
    home = Path(codex_home or os.environ.get("CODEX_HOME") or Path.home() / ".codex")
    cands = []
    if transcript and Path(transcript).is_file():
        cands.append(Path(transcript))
    cands += [f for f in _recent_rollouts(home) if f not in cands]
    best = None
    for f in cands:
        ev = _last_token_event(f)
        if not ev:
            continue
        ts = _parse_ts(ev.get("timestamp"), f.stat().st_mtime)
        if best is None or ts > best[0]:
            best = (ts, ev, f)
    if not best:
        return _empty("nenhum evento token_count com rate_limits nos logs do Codex (rode ao menos um turno)")
    ts, ev, path = best
    payload = ev["payload"]
    res = _empty()
    if now - ts > STALE_SECONDS:
        res["notes"].append(f"limites da conta: último evento do Codex há {int((now - ts) // 60)} min")
    for key in ("primary", "secondary"):
        w = (payload.get("rate_limits") or {}).get(key)
        if not isinstance(w, dict) or w.get("used_percent") is None:
            continue
        wm = w.get("window_minutes")
        short = (wm is not None and wm <= 720) or (wm is None and key == "primary")
        name = "five_hour_pct" if short else "week_pct"
        resets = w.get("resets_at")
        if resets is None and w.get("resets_in_seconds") is not None:
            resets = ts + float(w["resets_in_seconds"])
        if resets and resets > 1e12:  # milissegundos
            resets /= 1000
        if resets and resets <= now:
            res["notes"].append(f"{name}: janela já reiniciada, sem leitura nova")
            continue
        res["left"][name] = round(100 - float(w["used_percent"]), 1)
        if resets:
            res["meta"][name] = {"resets_at": resets}
    if transcript and Path(transcript) == path:
        info = payload.get("info") or {}
        window = info.get("model_context_window")
        used = (info.get("last_token_usage") or {}).get("input_tokens")
        if window and used is not None:
            res["left"]["session"] = max(0, int(window) - int(used))
            res["meta"]["session"] = {"total": int(window)}
            res["notes"].append("contexto do Codex estimado pelo input_tokens da última chamada")
    return res


# ----------------------------------------------------------------- Gemini CLI
def _gemini_path() -> Path:
    return live_dir() / f"gemini-{date.today().isoformat()}.json"


def gemini_increment() -> int:
    p = _gemini_path()
    d = load_json(p) or {"requests": 0}
    d["requests"] = int(d.get("requests", 0)) + 1
    write_json_atomic(p, d)
    return d["requests"]


def read_gemini(cfg: dict) -> dict:
    limit = int(cfg.get("gemini_daily_limit") or 0)
    if not limit:
        return _empty("limite diário do Gemini não definido: budget_check.py set --gemini-daily-limit N")
    used = int((load_json(_gemini_path()) or {}).get("requests", 0))
    res = _empty("Gemini: contagem local de requisições feitas com o hook instalado (estimativa, não é leitura da conta)")
    res["left"]["gemini_day_pct"] = round(max(0.0, 100 * (1 - used / limit)), 1)
    return res


def read(agent: str, session_id=None, transcript=None, cfg=None) -> dict:
    if agent == "claude":
        return read_claude(session_id)
    if agent == "codex":
        return read_codex(transcript)
    if agent == "gemini":
        return read_gemini(cfg or {})
    return _empty(f"agente desconhecido: {agent}")
