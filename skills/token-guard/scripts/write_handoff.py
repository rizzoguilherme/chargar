#!/usr/bin/env python3
"""token-guard: gera, mostra e arquiva handoffs entre modelos/sessões.

Somente biblioteca padrão.
  write   lê JSON (stdin ou --file) e grava .agent-handoff/handoff-<ts>.md + active.md
  show    imprime o handoff ativo
  archive move o handoff ativo para .agent-handoff/done/

Diretório: $AGENT_HANDOFF_DIR (padrão ./.agent-handoff). Estado do orçamento lido de
$TOKEN_GUARD_DIR/state.json (padrão ./.token-guard) para incluir o retrato do orçamento.
"""
import argparse
import json
import os
import re
import sys
import tempfile
from datetime import datetime
from pathlib import Path

SECTIONS = [
    ("done", "Já feito", "bullets"),
    ("next_steps", "Próximos passos (o primeiro deve ser executável sem pensar)", "numbered"),
    ("decisions", "Decisões e o porquê", "bullets"),
    ("files", "Arquivos envolvidos", "bullets"),
    ("commands", "Comandos úteis / de verificação", "code"),
    ("blockers", "Bloqueios e armadilhas", "bullets"),
]
SECRET_RE = re.compile(
    r"(sk-[A-Za-z0-9_\-]{16,}|ghp_[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16}|"
    r"(?i:(?:password|senha|token|secret|api[_-]?key)\s*[:=]\s*\S{6,}))"
)


def hdir() -> Path:
    return Path(os.environ.get("AGENT_HANDOFF_DIR", ".agent-handoff"))


def atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".tmp-", suffix=".md")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(tmp, path)


def budget_snapshot() -> str:
    p = Path(os.environ.get("TOKEN_GUARD_DIR", ".token-guard")) / "state.json"
    if not p.exists():
        return "_sem leituras registradas_"
    try:
        st = json.loads(p.read_text(encoding="utf-8"))
        last = st["history"][-1]
    except (json.JSONDecodeError, KeyError, IndexError):
        return "_sem leituras registradas_"
    parts = []
    for name, left in last["left"].items():
        total = st.get("totals", {}).get(name)
        pct = f" ({100 * left / total:.0f}%)" if total else ""
        parts.append(f"{name}: {left:,}{pct}")
    return f"nível **{last['level']}** em {last['ts']} — " + "; ".join(parts)


def render(d: dict) -> str:
    now = datetime.now().astimezone().isoformat(timespec="seconds")
    lines = [f"# Handoff — {d.get('title', 'tarefa sem título')}", ""]
    lines += [f"_Gerado em {now}_", ""]
    lines += ["## Objetivo", d.get("goal", "_não informado_"), ""]
    lines += ["## Estado atual", d.get("status", "_não informado_"), ""]
    for key, title, style in SECTIONS:
        items = d.get(key) or []
        if not items:
            continue
        lines.append(f"## {title}")
        if style == "code":
            lines += ["```bash", *items, "```"]
        else:
            for i, it in enumerate(items, 1):
                lines.append(f"{i}. {it}" if style == "numbered" else f"- {it}")
        lines.append("")
    if d.get("notes"):
        lines += ["## Notas", d["notes"], ""]
    check_cmd = f'"{sys.executable}" "{Path(__file__).resolve().parent / "budget_check.py"}" check --auto <claude|codex|gemini> --text'
    lines += [
        "## Orçamento no momento do handoff",
        "_Leitura datada, **histórica**: não é uma regra nem um bloqueio. Quem retoma deve reler a cota atual "
        f"(`{check_cmd}`, ou o aviso do hook) e decidir por ela._",
        budget_snapshot(),
        "",
    ]
    archive_cmd = f'"{sys.executable}" "{Path(__file__).resolve()}" archive'
    lines += [
        "## Para o próximo modelo",
        "Antes de continuar, confirme o estado real (git status, testes citados acima) contra este "
        "documento. Se divergirem, confie na realidade e registre a divergência. Qualquer menção a limite, aviso "
        "ou bloqueio do token-guard neste texto descreve o momento em que foi escrito; o que vale é o nível atual "
        "(hook ou `check`). Ao concluir a tarefa, "
        f"rode `{archive_cmd}` (a partir da pasta do projeto).",
        "",
    ]
    return "\n".join(lines)


def link_agent_files(active: Path) -> list:
    """Acrescenta (uma vez) um ponteiro ao handoff nos arquivos de instrução que já existem."""
    marker = "<!-- token-guard:handoff -->"
    note = f"\n{marker}\nSe `{active}` existir, leia-o antes de qualquer outra coisa: é o handoff da sessão anterior.\n"
    touched = []
    for name in ("AGENTS.md", "CLAUDE.md", "GEMINI.md"):
        p = Path(name)
        if p.exists() and marker not in p.read_text(encoding="utf-8"):
            with p.open("a", encoding="utf-8") as f:
                f.write(note)
            touched.append(name)
    return touched


def prune_auto(d: Path, keep: int = 5) -> None:
    """Mantém só os últimos handoffs automáticos (auto-*.md e llm-*.md)."""
    files = sorted([*d.glob("auto-*.md"), *d.glob("llm-*.md")], key=lambda p: p.stat().st_mtime, reverse=True)
    for p in files[keep:]:
        try:
            p.unlink()
        except OSError:
            pass


def _git(cwd: str, *argv: str) -> str:
    import subprocess

    try:
        r = subprocess.run(["git", "-C", cwd, *argv], capture_output=True, text=True, timeout=5)
        return r.stdout.strip() if r.returncode == 0 else ""
    except (OSError, subprocess.SubprocessError):
        return ""


def auto_handoff(reason: str, cwd=None, transcript=None, last_message=None):
    """Handoff mecânico (sem julgamento do modelo), para quando o orçamento acaba antes de o
    modelo escrever o dele. Nunca sobrescreve um handoff existente; devolve o caminho ou None."""
    import time

    d = hdir()
    cwd = cwd or os.getcwd()
    recent = [p for p in d.glob("*.md") if time.time() - p.stat().st_mtime < 600] if d.exists() else []
    if recent:
        return None  # já há um handoff recente (do modelo ou automático)
    status = _git(cwd, "status", "--short").splitlines()[:30]
    note = [
        f"Handoff **automático**, gerado por hook ({reason}); o modelo não chegou a escrever o dele.",
        f"Diretório: {cwd}",
    ]
    branch = _git(cwd, "rev-parse", "--abbrev-ref", "HEAD")
    if branch:
        note.append(f"Branch: {branch}. Últimos commits: " + " | ".join(_git(cwd, "log", "-3", "--oneline").splitlines()))
    if transcript:
        note.append(f"Transcript da sessão (ler as últimas mensagens): {transcript}")
    data = {
        "title": "Handoff automático (interrompido por orçamento)",
        "goal": "Retomar o trabalho interrompido por limite de orçamento; o objetivo exato deve ser recuperado do transcript.",
        "status": "interrompido; não há avaliação do que estava verificado",
        "next_steps": [
            "Ler as últimas mensagens do transcript indicado em Notas para recuperar o objetivo e o último passo",
            "Rodar `git status` e conferir os arquivos alterados listados abaixo",
        ],
        "files": status,
        "notes": "\n".join(note),
    }
    if last_message:
        data["notes"] += "\nÚltima mensagem do assistente (trecho): " + last_message[:1200].replace("\n", " ")
    text = render(data)
    if SECRET_RE.search(text):
        data["notes"] = "\n".join(note)  # descarta o trecho da mensagem
        text = render(data)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    path = d / f"auto-{stamp}.md"
    atomic_write(path, text)
    if not (d / "active.md").exists():
        atomic_write(d / "active.md", text)
    prune_auto(d)
    return str(path)


def cmd_write(args) -> int:
    raw = Path(args.file).read_text(encoding="utf-8") if args.file else sys.stdin.read()
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as e:
        sys.stderr.write(f"erro: JSON inválido ({e})\n")
        return 2
    if not isinstance(data, dict) or not data.get("goal") or not data.get("next_steps"):
        sys.stderr.write("erro: 'goal' e 'next_steps' são obrigatórios; sem eles o handoff não serve ao sucessor\n")
        return 2
    text = render(data)
    if SECRET_RE.search(text):
        sys.stderr.write("erro: o conteúdo parece conter um segredo (token/senha/chave). Cite o nome da variável, não o valor.\n")
        return 3
    d = hdir()
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    dated = d / f"handoff-{stamp}.md"
    atomic_write(dated, text)
    atomic_write(d / "active.md", text)
    out = {"written": str(dated), "active": str(d / "active.md")}
    if args.link_agent_files:
        out["linked_in"] = link_agent_files(d / "active.md")
    print(json.dumps(out, ensure_ascii=False))
    return 0


def cmd_show(_args) -> int:
    p = hdir() / "active.md"
    if not p.exists():
        sys.stderr.write("nenhum handoff ativo\n")
        return 1
    print(p.read_text(encoding="utf-8"))
    return 0


def cmd_archive(_args) -> int:
    p = hdir() / "active.md"
    if not p.exists():
        sys.stderr.write("nenhum handoff ativo\n")
        return 1
    dest = hdir() / "done" / f"handoff-{datetime.now().strftime('%Y%m%d-%H%M%S')}-done.md"
    dest.parent.mkdir(parents=True, exist_ok=True)
    os.replace(p, dest)
    print(json.dumps({"archived_to": str(dest)}, ensure_ascii=False))
    return 0


def main() -> int:
    for s in (sys.stdin, sys.stdout, sys.stderr):  # Windows: evita cp1252 no JSON e nos acentos
        try:
            s.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    w = sub.add_parser("write")
    w.add_argument("--file", help="JSON do handoff (padrão: stdin)")
    w.add_argument("--link-agent-files", action="store_true", help="acrescenta ponteiro em AGENTS.md/CLAUDE.md/GEMINI.md existentes")
    w.set_defaults(fn=cmd_write)
    sub.add_parser("show").set_defaults(fn=cmd_show)
    sub.add_parser("archive").set_defaults(fn=cmd_archive)
    args = ap.parse_args()
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
