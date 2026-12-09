#!/usr/bin/env python3
"""token-guard: instalador de um comando (somente biblioteca padrão; Windows, macOS, Linux).

    python install.py                 instala para os agentes detectados (Codex, Claude Code)
    python install.py install --agents codex,claude,gemini --dry-run
    python install.py doctor          verifica tudo e roda um teste real do hook
    python install.py uninstall [--purge]
    python install.py init-project    no projeto atual: .gitignore + ponteiro nos AGENTS.md/CLAUDE.md

O que faz, de forma idempotente (pode rodar de novo a qualquer momento, inclusive para atualizar):
  1. copia a skill para ~/.agents/skills/token-guard (Codex) e ~/.claude/skills/token-guard (Claude Code);
  2. mescla os hooks no arquivo do agente SEM tirar o que já existe (guarda um backup do original);
  3. no Claude Code, liga a status line coletora e encadeia a sua, se houver;
  4. cria o config global ~/.token-guard/config.json (vale para todos os projetos).
Gemini/Antigravity só entra se pedido com --agents gemini (os nomes de evento não foram confirmados).
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
SRC = HERE.parent
sys.path.insert(0, str(HERE))
import print_hook_config as phc  # noqa: E402

MARK = "guard_hook.py"
STATUS_MARK = "claude_statusline.py"
VERSION = (SRC / "VERSION").read_text(encoding="utf-8").strip() if (SRC / "VERSION").exists() else "dev"
IGNORE = shutil.ignore_patterns("__pycache__", "*.pyc", "evals", "tests", ".git", ".github")


# ---------- caminhos ----------
def homes():
    h = Path.home()
    return {
        "codex": Path(os.environ.get("CODEX_HOME", h / ".codex")),
        "claude": Path(os.environ.get("CLAUDE_CONFIG_DIR", h / ".claude")),
        "gemini": h / ".gemini",
    }


def skill_targets(agents):
    h = Path.home()
    t = {"codex": h / ".agents" / "skills" / "token-guard", "claude": homes()["claude"] / "skills" / "token-guard"}
    return {a: t[a] for a in agents if a in t}


def hooks_file(agent):
    base = homes()[agent]
    return {"codex": base / "hooks.json", "claude": base / "settings.json", "gemini": base / "settings.json"}[agent]


def detect():
    found = []
    for a, binary in (("codex", "codex"), ("claude", "claude"), ("gemini", "gemini")):
        if homes()[a].exists() or shutil.which(binary):
            found.append(a)
    return [a for a in found if a != "gemini"]  # gemini só por pedido explícito


# ---------- JSON seguro ----------
def read_json(p: Path):
    """None se não existe; levanta ValueError se existe e é inválido (nunca sobrescrever)."""
    if not p.exists():
        return None
    raw = p.read_text(encoding="utf-8-sig")
    if not raw.strip():
        return {}
    d = json.loads(raw)
    if not isinstance(d, dict):
        raise ValueError("raiz do JSON não é um objeto")
    return d


def write_json(p: Path, d: dict, dry: bool):
    if dry:
        return
    p.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=p.parent, prefix=".tg-", suffix=".json")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False, indent=2)
        f.write("\n")
    os.replace(tmp, p)


def backup_once(p: Path, dry: bool):
    b = p.with_name(p.name + ".tg-backup")
    if p.exists() and not b.exists() and not dry:
        shutil.copy2(p, b)
        return str(b)
    return None


def is_ours(group) -> bool:
    return isinstance(group, dict) and any(MARK in str(h.get("command", "")) for h in group.get("hooks", []) if isinstance(h, dict))


def merge_hooks(cur: dict, ours: dict) -> dict:
    hooks = cur.setdefault("hooks", {})
    if not isinstance(hooks, dict):
        raise ValueError("'hooks' existe mas não é um objeto")
    for event, groups in ours["hooks"].items():
        kept = [g for g in hooks.get(event, []) if not is_ours(g)]  # troca versão antiga (atualização)
        hooks[event] = kept + groups
    return cur


def strip_hooks(cur: dict) -> int:
    n = 0
    hooks = cur.get("hooks")
    if not isinstance(hooks, dict):
        return 0
    for event in list(hooks):
        kept = [g for g in hooks[event] if not is_ours(g)]
        n += len(hooks[event]) - len(kept)
        if kept:
            hooks[event] = kept
        else:
            del hooks[event]
    if not hooks:
        del cur["hooks"]
    return n


def codex_toml_has_hooks(base: Path) -> bool:
    """True se config.toml DEFINE hooks. Tabelas [hooks.state...] guardam só a aprovação feita em /hooks."""
    p = base / "config.toml"
    try:
        lines = p.read_text(encoding="utf-8-sig").splitlines()
    except OSError:
        return False
    for line in lines:
        t = line.strip().strip("[]").strip()
        if (line.strip().startswith("[")) and (t == "hooks" or t.startswith("hooks.")) and not t.startswith("hooks.state"):
            return True
    return False


# ---------- instalar ----------
def install_skill(agents, dry, log):
    done = {}
    for a, dest in skill_targets(agents).items():
        if dest.resolve() == SRC.resolve():
            log(f"[{a}] skill já está em {dest}")
            done[a] = dest
            continue
        old = (dest / "VERSION").read_text(encoding="utf-8").strip() if (dest / "VERSION").exists() else None
        if not dry:
            if dest.exists():
                shutil.rmtree(dest)  # substitui por inteiro: os dados do usuário ficam no projeto e em ~/.token-guard, não aqui
            shutil.copytree(SRC, dest, ignore=IGNORE)
        what = "instalada" if old is None else (f"atualizada {old} -> {VERSION}" if old != VERSION else f"reinstalada ({VERSION})")
        log(f"[{a}] skill {'seria ' if dry else ''}{what} em {dest}")
        done[a] = dest
    return done


def install_agent(a, skill_dir, python, dry, log, warn):
    f = hooks_file(a)
    cfg, _ = phc.build(a, skill_dir, python)
    if a == "codex" and codex_toml_has_hooks(homes()["codex"]):
        warn("[codex] config.toml já define [hooks]; o Codex aceita um só formato por camada. "
             "Nada foi alterado: adicione a configuração à mão (python print_hook_config.py --agent codex).")
        return False
    try:
        cur = read_json(f)
    except ValueError as e:
        warn(f"[{a}] {f} não é um JSON válido ({e}). Nada foi alterado; corrija o arquivo e rode de novo.")
        return False
    cur = cur or {}
    b = backup_once(f, dry)
    if a == "claude":
        sl = cur.get("statusLine")
        ours = cfg["statusLine"]
        orig_file = Path.home() / ".token-guard" / "statusline-original.txt"
        orig = None
        if isinstance(sl, dict) and sl.get("command") and STATUS_MARK not in str(sl["command"]):
            orig = str(sl["command"])
            if not dry:
                orig_file.parent.mkdir(parents=True, exist_ok=True)
                orig_file.write_text(orig, encoding="utf-8")
            log("[claude] sua status line atual foi encadeada (sai antes da nossa)")
        elif orig_file.exists() and isinstance(sl, dict) and STATUS_MARK in str(sl.get("command", "")):
            orig = orig_file.read_text(encoding="utf-8")  # reinstalação: mantém o encadeamento
        if orig:
            ours = {**ours, "command": ours["command"] + " --chain " + json.dumps(orig, ensure_ascii=False)}
        cur["statusLine"] = ours
    try:
        cur = merge_hooks(cur, cfg)
    except ValueError as e:
        warn(f"[{a}] {e}. Nada foi alterado.")
        return False
    write_json(f, cur, dry)
    log(f"[{a}] hooks {'seriam mesclados' if dry else 'mesclados'} em {f}" + (f" (backup: {b})" if b else ""))
    return True


def ensure_global(dry, log):
    import budget_check as bc

    p = bc.global_path()
    if not p.exists():
        if not dry:
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text("{}\n", encoding="utf-8")
        log(f"config global criado em {p} (use `budget_check.py set --global ...` para ajustar)")


def cmd_install(a) -> int:
    log = lambda m: print(m)  # noqa: E731
    warns = []
    agents = [x.strip() for x in a.agents.split(",")] if a.agents != "auto" else detect()
    bad = [x for x in agents if x not in ("codex", "claude", "gemini")]
    if bad or not agents:
        print(f"nenhum agente para instalar (detectados: {detect() or 'nenhum'}). Use --agents codex,claude,gemini")
        return 2
    print(f"token-guard {VERSION} — agentes: {', '.join(agents)}{'  [simulação]' if a.dry_run else ''}")
    dirs = install_skill([x for x in agents if x != "gemini"], a.dry_run, log)
    py = a.python or ("python" if os.name == "nt" else "python3")
    if not shutil.which(py.split()[0]):
        warns.append(f"o comando `{py}` não foi encontrado no PATH; os hooks usariam um interpretador inexistente. Use --python py (ou o caminho do Python).")
    ok = []
    for ag in agents:
        sd = dirs.get(ag) or dirs.get("codex") or dirs.get("claude") or SRC
        if install_agent(ag, sd, py, a.dry_run, log, warns.append):
            ok.append(ag)
    ensure_global(a.dry_run, log)
    for w in warns:
        print("AVISO:", w)
    if ok and not a.dry_run:
        print("\nPróximos passos:")
        if "codex" in ok:
            print("  • Codex: abra o Codex e rode /hooks para aprovar os hooks (uma vez).")
        if "claude" in ok:
            print("  • Claude Code: reinicie a sessão para carregar status line e hooks.")
        if "gemini" in ok:
            print("  • Gemini/Antigravity: confirme que os hooks disparam (eventos não verificados).")
        print("  • Verifique tudo: python \"" + str(Path(dirs.get(ok[0], SRC)) / "scripts" / "install.py") + "\" doctor")
    return 0 if ok or a.dry_run else 1


# ---------- desinstalar ----------
def cmd_update(a) -> int:
    """Se esta pasta é um clone git, puxa a versão nova e reinstala."""
    if (SRC / ".git").exists():
        r = subprocess.run(["git", "-C", str(SRC), "pull", "--ff-only"], capture_output=True, text=True, encoding="utf-8", errors="replace")
        print((r.stdout + r.stderr).strip())
        if r.returncode != 0:
            print("git pull falhou; nada foi reinstalado.")
            return 1
        return subprocess.call([sys.executable, str(SRC / "scripts" / "install.py"), "install", "--agents", a.agents] + (["--python", a.python] if a.python else []))
    print("Esta pasta não é um clone git. Baixe a versão nova (git clone ou zip), extraia e rode install.py dela.")
    return 1


def cmd_uninstall(a) -> int:
    for ag in ("codex", "claude", "gemini"):
        f = hooks_file(ag)
        try:
            cur = read_json(f)
        except ValueError as e:
            print(f"[{ag}] {f} inválido ({e}); não mexi.")
            continue
        if not cur:
            continue
        n = strip_hooks(cur)
        sl = cur.get("statusLine")
        if ag == "claude" and isinstance(sl, dict) and STATUS_MARK in str(sl.get("command", "")):
            orig_file = Path.home() / ".token-guard" / "statusline-original.txt"
            if "--chain" in str(sl["command"]) and orig_file.exists():
                cur["statusLine"] = {"type": "command", "command": orig_file.read_text(encoding="utf-8")}
                print("[claude] sua status line original foi restaurada")
            else:
                del cur["statusLine"]
            n += 1
        if n:
            if not a.dry_run:
                write_json(f, cur, False)
            print(f"[{ag}] {n} entrada(s) removida(s) de {f}")
    if a.purge:
        for ag, d in skill_targets(["codex", "claude"]).items():
            if d.exists() and not a.dry_run:
                shutil.rmtree(d)
                print(f"[{ag}] pasta removida: {d}")
    print("Dados do projeto (.token-guard/, .agent-handoff/) e ~/.token-guard não foram apagados.")
    return 0


# ---------- init-project ----------
def cmd_init_project(a) -> int:
    cwd = Path.cwd()
    gi = cwd / ".gitignore"
    wanted = [".agent-handoff/", ".token-guard/"]
    if (cwd / ".git").exists() or gi.exists():
        have = gi.read_text(encoding="utf-8", errors="replace").splitlines() if gi.exists() else []
        add = [w for w in wanted if w not in have]
        if add:
            with gi.open("a", encoding="utf-8") as f:
                f.write(("\n" if have and have[-1] != "" else "") + "# token-guard\n" + "\n".join(add) + "\n")
            print(f".gitignore: adicionado {', '.join(add)}")
        else:
            print(".gitignore já cobre os dois diretórios")
    import write_handoff as wh

    d = wh.hdir() / "active.md"
    touched = wh.link_agent_files(d)
    print("ponteiro de handoff acrescentado em:", ", ".join(touched) if touched else "(nenhum AGENTS.md/CLAUDE.md/GEMINI.md novo)")
    return 0


# ---------- doctor ----------
def run_hook(command: str, env_extra: dict, payload: dict):
    env = {**os.environ, **env_extra}
    r = subprocess.run(command, input=json.dumps(payload), capture_output=True, text=True, shell=True, timeout=30, env=env, encoding="utf-8", errors="replace")
    return r


def cmd_doctor(a) -> int:
    import budget_check as bc

    problems = 0
    ok = lambda m: print(f"  ok   {m}")  # noqa: E731

    def bad(m):
        nonlocal problems
        problems += 1
        print(f"  FALHA {m}")

    vers = {}
    for ag, d in skill_targets(["codex", "claude"]).items():
        if (d / "VERSION").exists():
            vers[ag] = (d / "VERSION").read_text(encoding="utf-8").strip()
    if len(set(vers.values())) > 1:
        bad(f"cópias da skill em versões diferentes: {vers} (rode install.py para alinhar)")
    print(f"token-guard {VERSION} — Python {sys.version.split()[0]} em {sys.executable}")
    for ag in ("codex", "claude", "gemini"):
        f = hooks_file(ag)
        try:
            cur = read_json(f)
        except ValueError as e:
            bad(f"[{ag}] {f} é JSON inválido: {e}")
            continue
        events = {}
        for ev, groups in ((cur or {}).get("hooks") or {}).items():
            for g in groups:
                if is_ours(g):
                    events[ev] = g["hooks"][0]["command"]
        if not events:
            if ag != "gemini" and homes()[ag].exists():
                bad(f"[{ag}] agente presente mas hooks não instalados (rode: python install.py)")
            continue
        print(f"[{ag}] {f}")
        first = next(iter(events.values()))
        interp = first.split()[0].strip('"')
        ok(f"hooks: {', '.join(events)}") if len(events) >= 3 else bad(f"hooks incompletos: {', '.join(events)}")
        if not shutil.which(interp):
            bad(f"interpretador `{interp}` não está no PATH")
        script = first.split('"')[1] if '"' in first else ""
        if script and not Path(script).exists():
            bad(f"script não existe: {script}")
        else:
            ok("script do hook existe")
        # teste real: executa o comando exatamente como o agente executaria, em estado isolado
        with tempfile.TemporaryDirectory() as td:
            env = {"TOKEN_GUARD_DIR": str(Path(td) / "st"), "TOKEN_GUARD_LIVE": str(Path(td) / "live"), "AGENT_HANDOFF_DIR": str(Path(td) / "ho"), "TOKEN_GUARD_HOME": str(Path(td) / "home")}
            try:
                r = run_hook(events.get("UserPromptSubmit") or events.get("BeforeAgent") or first, env, {"session_id": "doctor", "cwd": td})
                ok("o comando do hook executa (saída 0)") if r.returncode == 0 else bad(f"hook saiu com {r.returncode}: {r.stderr.strip()[:200]}")
                if r.stderr.strip():
                    bad(f"stderr do hook: {r.stderr.strip()[:200]}")
            except (OSError, subprocess.SubprocessError) as e:
                bad(f"não consegui executar o hook: {e}")
        if ag == "claude":
            sl = (cur or {}).get("statusLine", {})
            ok("status line coletora ligada") if STATUS_MARK in str(sl.get("command", "")) else bad("status line coletora não está ligada")
            snap = Path(os.environ.get("TOKEN_GUARD_LIVE", Path.home() / ".token-guard" / "live")) / "claude-latest.json"
            ok("snapshot do Claude encontrado") if snap.exists() else print("  info snapshot do Claude ainda não existe (aparece após a 1ª resposta numa sessão interativa)")
        if ag == "codex":
            if codex_toml_has_hooks(homes()["codex"]):
                bad("config.toml também define [hooks]: o Codex aceita um só formato por camada")
            print("  info o Codex exige aprovar os hooks uma vez em /hooks (não dá para verificar daqui)")
    print("[leitura de cota]")
    import sources

    for ag in ("codex", "claude"):
        if not homes()[ag].exists():
            continue
        try:
            res = sources.read(ag, session_id=None, transcript=None, cfg=bc.effective_config({}))
            if res["left"]:
                ok(f"{ag}: " + ", ".join(f"{k}={v:.0f}%" if bc.is_pct(k) else f"{k}={v:,}" for k, v in res["left"].items()))
            else:
                print(f"  info {ag}: sem leitura agora ({'; '.join(res['notes'])[:160]})")
        except Exception as e:  # noqa: BLE001
            bad(f"{ag}: erro ao ler cota: {e}")
    st = bc.load()
    cfg = bc.effective_config(st)
    print("[configuração efetiva]", json.dumps({k: cfg[k] for k in ("warn_pct", "handoff_pct", "stop_pct", "reserve", "stop_reserve", "llm_summarize")}, ensure_ascii=False))
    ov = st.get("override") or {}
    if ov.get("expires", 0) > time.time():
        print(f"  info há um override temporário ativo (expira em {int((ov['expires'] - time.time()) / 60)} min): {ov['config']}")
    if cfg["handoff_pct"] > 0.3 or cfg["warn_pct"] > 0.6:
        bad("limites muito altos (sobra de teste?). Rode: budget_check.py reset")
    try:
        import urllib.request

        urllib.request.build_opener(urllib.request.ProxyHandler({})).open(cfg["llm_url"].rstrip("/") + "/api/tags", timeout=2).close()
        ok(f"Ollama responde em {cfg['llm_url']}" + ("" if cfg["llm_summarize"] else " (resumo local desligado: set --global --llm-summarize on)"))
    except Exception:  # noqa: BLE001
        print("  info Ollama não responde (só importa se for usar o resumo local)")
    print("\nResultado:", "tudo certo" if not problems else f"{problems} problema(s) acima")
    return 0 if not problems else 1


def main() -> int:
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd")
    i = sub.add_parser("install", help="instala (padrão)")
    i.add_argument("--agents", default="auto", help="auto | codex,claude,gemini")
    i.add_argument("--python", help="comando do Python nos hooks (padrão: python no Windows, python3 nos demais)")
    i.add_argument("--dry-run", action="store_true")
    i.set_defaults(fn=cmd_install)
    up = sub.add_parser("update", help="git pull nesta pasta e reinstala")
    up.add_argument("--agents", default="auto")
    up.add_argument("--python")
    up.set_defaults(fn=cmd_update)
    u = sub.add_parser("uninstall")
    u.add_argument("--purge", action="store_true", help="também apaga as pastas da skill")
    u.add_argument("--dry-run", action="store_true")
    u.set_defaults(fn=cmd_uninstall)
    sub.add_parser("doctor").set_defaults(fn=cmd_doctor)
    sub.add_parser("init-project").set_defaults(fn=cmd_init_project)
    argv = sys.argv[1:]
    if not argv or argv[0] not in ("install", "update", "uninstall", "doctor", "init-project", "-h", "--help"):
        argv = ["install", *argv]  # `install.py --dry-run` == `install.py install --dry-run`
    a = ap.parse_args(argv)
    return a.fn(a)


if __name__ == "__main__":
    sys.exit(main())
