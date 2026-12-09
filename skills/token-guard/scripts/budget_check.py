#!/usr/bin/env python3
"""token-guard: acompanha o orçamento de tokens (sessão, semana, janela de 5h, disponível).

Somente biblioteca padrão. Estado em $TOKEN_GUARD_DIR/state.json (padrão: ./.token-guard).

Orçamentos em tokens: session, week, avail. Orçamentos em porcentagem restante (vindos de
leitura automática): five_hour_pct, week_pct, gemini_day_pct.

Códigos de saída do `check`: 0 ok, 10 warn, 20 handoff, 30 stop, 2 erro de uso.
"""
import argparse
import json
import os
import re
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path

LEVELS = ["ok", "warn", "handoff", "stop"]
EXIT = {"ok": 0, "warn": 10, "handoff": 20, "stop": 30}
TOKEN_BUDGETS = ["session", "week", "avail"]
PCT_BUDGETS = ["five_hour_pct", "week_pct"]
DEFAULTS = {
    "warn_pct": 0.25,
    "handoff_pct": 0.10,
    "stop_pct": 0.04,
    # Reservas absolutas: garantem espaço para escrever o handoff mesmo sem totais.
    "reserve": 30000,
    "stop_reserve": 10000,
    "gemini_daily_limit": 0,
    # Resumo do handoff por modelo local (Ollama); desligado por padrão.
    "llm_summarize": 0,
    "llm_model": "gpt-oss:20b",
    "llm_url": "http://localhost:11434",
    "llm_num_ctx": 32000,
}
STR_KEYS = {"llm_model", "llm_url"}
HISTORY_MAX = 200


def state_path() -> Path:
    return Path(os.environ.get("TOKEN_GUARD_DIR", ".token-guard")) / "state.json"


def global_path() -> Path:
    return Path(os.environ.get("TOKEN_GUARD_HOME", str(Path.home() / ".token-guard"))) / "config.json"


def load_global() -> dict:
    try:
        d = json.loads(global_path().read_text(encoding="utf-8-sig"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def effective_config(st: dict) -> dict:
    """Padrões < config global (~/.token-guard/config.json) < config do projeto < override temporário."""
    cfg = {**DEFAULTS, **load_global(), **st.get("config", {})}
    ov = st.get("override") or {}
    if ov.get("expires", 0) > time.time():
        cfg.update(ov.get("config", {}))
    return cfg


def parse_duration(text: str) -> int:
    m = re.fullmatch(r"(\d+)\s*([smhd]?)", text.strip().lower())
    if not m:
        raise ValueError(f"duração inválida: {text!r} (use 30m, 2h, 1d)")
    return int(m.group(1)) * {"": 60, "s": 1, "m": 60, "h": 3600, "d": 86400}[m.group(2)]


def load() -> dict:
    p = state_path()
    if p.exists():
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            sys.stderr.write(f"aviso: {p} corrompido; recomeçando o estado\n")
    return {"config": {}, "totals": {}, "history": []}


def save(state: dict) -> None:
    p = state_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=p.parent, prefix=".state-", suffix=".json")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)
    os.replace(tmp, p)  # escrita atômica


def parse_number(text: str) -> int:
    """Aceita '412000', '412,000', '412.000', '1.5M', '300k'."""
    t = text.strip().lower().replace(" ", "")
    mult = 1
    if t.endswith("m"):
        mult, t = 1_000_000, t[:-1]
    elif t.endswith("k"):
        mult, t = 1_000, t[:-1]
    if re.fullmatch(r"\d{1,3}([.,]\d{3})+", t):  # separador de milhar
        t = re.sub(r"[.,]", "", t)
    else:
        t = t.replace(",", ".")
    return int(round(float(t) * mult))


def parse_line(line: str) -> int:
    m = re.search(r"([\d][\d.,]*\s*[kKmM]?)\s*tokens?\s*(?:left|restantes?|remaining)", line)
    if not m:
        raise ValueError("nenhum padrão 'N tokens left' encontrado")
    return parse_number(m.group(1))


def is_pct(name: str) -> bool:
    return name.endswith("_pct")


def level_for(left: float, total, cfg: dict, absolute: bool = True) -> str:
    lvl = "ok"
    if absolute:
        if left <= cfg["stop_reserve"]:
            return "stop"
        if left <= cfg["reserve"]:
            lvl = "handoff"
    if total:
        pct = left / total
        if pct <= cfg["stop_pct"]:
            return "stop"
        if pct <= cfg["handoff_pct"]:
            lvl = max(lvl, "handoff", key=LEVELS.index)
        elif pct <= cfg["warn_pct"]:
            lvl = max(lvl, "warn", key=LEVELS.index)
    return lvl


def burn(history: list, name: str, current: float):
    """Consumo desde a leitura anterior do mesmo orçamento (None se não houver)."""
    for h in reversed(history):
        if name in h.get("left", {}):
            d = h["left"][name] - current
            return d if d > 0 else 0
    return None


RECS = {
    "ok": "Orçamento saudável. Siga normalmente e cheque no próximo marco.",
    "warn": "Termine a unidade atual, evite passos caros e cheque a cada marco. Prepare os fatos do handoff.",
    "handoff": "Pare de abrir frentes novas e escreva o handoff agora (scripts/write_handoff.py write).",
    "stop": "Escreva um handoff enxuto imediatamente e encerre avisando o usuário.",
}


def evaluate(left: dict, st: dict, cost: int = 0, meta: dict = None) -> dict:
    """Avalia leituras (sem gravar nada). `meta[name]` pode ter `total` e `resets_at` (epoch)."""
    cfg = effective_config(st)
    meta = meta or {}
    now = time.time()
    details = {}
    for name, v in left.items():
        pct = is_pct(name)
        total = 100 if pct else (meta.get(name, {}).get("total") or st.get("totals", {}).get(name))
        projected = v if pct else v - cost
        d = {
            "left": v,
            "unit": "%" if pct else "tokens",
            "total": total,
            "pct_left": round(100 * v / total, 1) if total else None,
            "projected_after_next_step": projected,
            "level": level_for(projected, total, cfg, absolute=not pct),
            "burn_since_last_check": burn(st.get("history", []), name, v),
        }
        resets = meta.get(name, {}).get("resets_at")
        if resets:
            d["resets_at"] = resets
            d["resets_in_minutes"] = max(0, int((resets - now) / 60))
        details[name] = d

    def rank(n):
        pl = details[n]["pct_left"]
        return (LEVELS.index(details[n]["level"]), -(pl if pl is not None else 100.0))

    binding = max(details, key=rank)
    worst = details[binding]["level"]
    b = details[binding]
    steps_left = None
    if b["burn_since_last_check"] and b["unit"] == "tokens":
        steps_left = max(0, int((b["left"] - cfg["reserve"]) // b["burn_since_last_check"]))
    return {
        "level": worst,
        "binding": binding,
        "recommendation": RECS[worst],
        "next_step_cost": cost,
        "estimated_checks_until_handoff_at_current_burn": steps_left,
        "budgets": details,
        "checked_at": datetime.now().astimezone().isoformat(timespec="seconds"),
    }


def record(st: dict, left: dict, out: dict) -> None:
    st.setdefault("history", []).append(
        {"ts": out["checked_at"], "left": left, "level": out["level"], "binding": out["binding"]}
    )
    st["history"] = st["history"][-HISTORY_MAX:]
    save(st)


def _coerce(key: str, v):
    if key in STR_KEYS:
        return str(v)
    if key == "llm_summarize":
        return 1 if str(v).lower() in ("on", "1", "true", "sim") else 0
    return float(v) if key.endswith("pct") else parse_number(str(v))


def cmd_set(args) -> int:
    changes = {k: _coerce(k, getattr(args, k)) for k in DEFAULTS if getattr(args, k) is not None}
    try:
        if args.for_:  # override temporário: expira sozinho, não fica preso depois de um teste
            secs = parse_duration(args.for_)
            st = load()
            st["override"] = {"config": changes, "expires": time.time() + secs}
            save(st)
            print(json.dumps({"override": changes, "expira_em_min": secs // 60}, ensure_ascii=False))
            return 0
    except ValueError as e:
        sys.stderr.write(f"erro: {e}\n")
        return 2
    if args.global_:
        g = load_global()
        g.update(changes)
        p = global_path()
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(g, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps({"global": g, "arquivo": str(p)}, ensure_ascii=False, indent=2))
        return 0
    st = load()
    for name in TOKEN_BUDGETS:
        v = getattr(args, f"{name}_total")
        if v is not None:
            st.setdefault("totals", {})[name] = parse_number(v)
    st.setdefault("config", {}).update(changes)
    save(st)
    print(json.dumps({"config": effective_config(st), "totals": st.get("totals", {})}, ensure_ascii=False, indent=2))
    return 0


def cmd_reset(args) -> int:
    """Remove config do projeto e override (volta ao global/padrões). Mantém o histórico."""
    st = load()
    st["config"], st["totals"] = {}, {}
    st.pop("override", None)
    save(st)
    print(json.dumps({"config": effective_config(st)}, ensure_ascii=False, indent=2))
    return 0


def cmd_status(args) -> int:
    st = load()
    ov = st.get("override") or {}
    active = ov.get("expires", 0) > time.time()
    print(json.dumps({
        "estado": str(state_path().resolve()), "estado_existe": state_path().exists(),
        "global": str(global_path()), "global_existe": global_path().exists(),
        "config_efetiva": effective_config(st),
        "override_ativo": ({"config": ov["config"], "expira_em_min": int((ov["expires"] - time.time()) / 60)} if active else None),
        "totais": st.get("totals", {}),
    }, ensure_ascii=False, indent=2))
    return 0


def cmd_check(args) -> int:
    st = load()
    cfg = effective_config(st)
    left, meta, notes = {}, {}, []
    try:
        if args.auto:
            import sources

            res = sources.read(args.auto, session_id=args.session_id, transcript=args.transcript, cfg=cfg)
            left.update(res["left"])
            meta.update(res["meta"])
            notes += res["notes"]
        if args.parse_line:
            left["session"] = parse_line(args.parse_line)
        for name in TOKEN_BUDGETS:
            v = getattr(args, f"{name}_left")
            if v is not None:
                left[name] = parse_number(v)
        if args.five_hour_pct_left is not None:
            left["five_hour_pct"] = float(args.five_hour_pct_left)
        if args.week_pct_left is not None:
            left["week_pct"] = float(args.week_pct_left)
        cost = parse_number(args.next_step_cost) if args.next_step_cost else 0
    except ValueError as e:
        sys.stderr.write(f"erro: {e}\n")
        return 2
    if not left:
        sys.stderr.write("erro: nenhuma leitura. Informe --session-left/--week-left/--avail-left/"
                         "--five-hour-pct-left/--week-pct-left/--parse-line ou use --auto {claude,codex,gemini}\n")
        for n in notes:
            sys.stderr.write(f"nota: {n}\n")
        return 2

    out = evaluate(left, st, cost, meta)
    if notes:
        out["notes"] = notes
    record(st, left, out)

    if args.text:
        b = out["budgets"][out["binding"]]
        amount = f"{b['left']}%" if b["unit"] == "%" else f"{b['left']:,} tokens"
        extra = f" ({b['pct_left']}%)" if b["unit"] == "tokens" and b["pct_left"] is not None else ""
        print(f"[token-guard] {out['level'].upper()} — manda: {out['binding']}, restam {amount}{extra}. {out['recommendation']}")
    else:
        print(json.dumps(out, ensure_ascii=False, indent=2))
    return EXIT[out["level"]]


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("set", help="define totais e limites (persistente)")
    for name in TOKEN_BUDGETS:
        s.add_argument(f"--{name}-total", help=f"total do orçamento '{name}' (aceita 300k, 1.5M)")
    s.add_argument("--warn-pct", dest="warn_pct", help="fração restante para warn (padrão 0.25)")
    s.add_argument("--handoff-pct", dest="handoff_pct", help="fração restante para handoff (padrão 0.10)")
    s.add_argument("--stop-pct", dest="stop_pct", help="fração restante para stop (padrão 0.04)")
    s.add_argument("--reserve", help="tokens restantes que disparam handoff (padrão 30000)")
    s.add_argument("--stop-reserve", dest="stop_reserve", help="tokens restantes que disparam stop (padrão 10000)")
    s.add_argument("--gemini-daily-limit", dest="gemini_daily_limit", help="requisições/dia do seu plano Gemini (para a contagem local)")
    s.add_argument("--llm-summarize", dest="llm_summarize", choices=["on", "off"], help="resumo do handoff por modelo local (Ollama) quando a cota acaba antes do handoff do modelo")
    s.add_argument("--llm-model", dest="llm_model", help="modelo do Ollama (padrão gpt-oss:20b)")
    s.add_argument("--llm-url", dest="llm_url", help="URL do Ollama (padrão http://localhost:11434; só loopback)")
    s.add_argument("--llm-num-ctx", dest="llm_num_ctx", help="num_ctx enviado ao Ollama (padrão 32000)")
    s.add_argument("--global", dest="global_", action="store_true", help="grava no config global (~/.token-guard/config.json), valendo para todos os projetos")
    s.add_argument("--for", dest="for_", metavar="DURACAO", help="aplica so por um tempo (30m, 2h): ideal para testes, expira sozinho")
    s.set_defaults(fn=cmd_set)
    sub.add_parser("reset", help="apaga config/totais do projeto e overrides").set_defaults(fn=cmd_reset)
    sub.add_parser("status", help="mostra de onde vem cada configuracao").set_defaults(fn=cmd_status)

    c = sub.add_parser("check", help="registra uma leitura e devolve o nível")
    for name in TOKEN_BUDGETS:
        c.add_argument(f"--{name}-left", help=f"tokens restantes do orçamento '{name}'")
    c.add_argument("--five-hour-pct-left", help="% restante da janela de 5h")
    c.add_argument("--week-pct-left", help="% restante da janela semanal")
    c.add_argument("--auto", choices=["claude", "codex", "gemini"], help="lê as fontes automáticas desse agente")
    c.add_argument("--session-id", help="id da sessão (para --auto claude)")
    c.add_argument("--transcript", help="caminho do log da sessão (para --auto codex)")
    c.add_argument("--parse-line", help="texto como '<total_tokens>412000 tokens left</total_tokens>' (vira --session-left)")
    c.add_argument("--next-step-cost", help="custo estimado do próximo passo, em tokens")
    c.add_argument("--text", action="store_true", help="saída de uma linha em vez de JSON")
    c.set_defaults(fn=cmd_check)
    return ap


def main() -> int:
    import sources

    sources.force_utf8()
    args = build_parser().parse_args()
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
