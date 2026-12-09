#!/usr/bin/env python3
"""Imprime o trecho de configuração de hooks para um agente, já com o caminho desta skill.

    print_hook_config.py --agent {claude,codex,gemini} [--skill-dir DIR] [--python CMD]

Só imprime; não altera nenhum arquivo seu. Mescle o JSON com a configuração existente.
No Windows o interpretador padrão é `python` (não existe `python3`) e os caminhos saem com
barras normais entre aspas duplas, que funcionam em bash, PowerShell e cmd.
"""
import argparse
import json
import os
from pathlib import Path


def build(agent: str, skill_dir, python: str):
    """Devolve (config, onde_colocar) para o agente, com os caminhos desta skill."""
    scripts = Path(skill_dir) / "scripts"

    def cmd(script: Path, *rest: str) -> str:
        path = script.as_posix().replace("\\", "/")  # barras normais: valem em bash, PowerShell e cmd
        return f'{python} "{path}"' + (" " + " ".join(rest) if rest else "")

    hook = scripts / "guard_hook.py"

    def h(event: str, ms: bool = False, name: bool = False) -> dict:
        d = {"type": "command", "command": cmd(hook, f"--agent {agent} --event {event}")}
        d["timeout"] = 10000 if ms else 10
        if name:
            d["name"] = f"token-guard-{event}"
        return d

    if agent == "claude":
        cfg = {
            "statusLine": {"type": "command", "command": cmd(scripts / "claude_statusline.py")},
            "hooks": {
                "SessionStart": [{"matcher": "startup|resume|clear|compact", "hooks": [h("start")]}],
                "UserPromptSubmit": [{"hooks": [h("prompt")]}],
                "PostToolUse": [{"matcher": "*", "hooks": [h("tool")]}],
                "Stop": [{"hooks": [h("stop")]}],
            },
        }
        where = "~/.claude/settings.json (global) ou .claude/settings.json (projeto)"
    elif agent == "codex":
        cfg = {
            "hooks": {
                "SessionStart": [{"hooks": [h("start")]}],
                "UserPromptSubmit": [{"hooks": [h("prompt")]}],
                "PostToolUse": [{"hooks": [h("tool")]}],
                "Stop": [{"hooks": [h("stop")]}],
            }
        }
        where = "~/.codex/hooks.json ou <repo>/.codex/hooks.json (depois aprove com /hooks no Codex)"
    else:
        cfg = {
            "hooks": {
                "SessionStart": [{"hooks": [h("start", True, True)]}],
                "BeforeAgent": [{"hooks": [h("prompt", True, True)]}],
                "BeforeModel": [{"hooks": [h("count", True, True)]}],
                "AfterTool": [{"matcher": ".*", "hooks": [h("tool", True, True)]}],
            }
        }
        where = "~/.gemini/settings.json ou .gemini/settings.json (projeto)"
    return cfg, where


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--agent", required=True, choices=["claude", "codex", "gemini"])
    ap.add_argument("--skill-dir", default=str(Path(__file__).resolve().parent.parent))
    ap.add_argument("--python", default="python" if os.name == "nt" else "python3", help="comando do Python (padrão: python no Windows, python3 nos demais)")
    a = ap.parse_args()
    cfg, where = build(a.agent, a.skill_dir, a.python)
    print(f"# Coloque em: {where}")
    print(json.dumps(cfg, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
