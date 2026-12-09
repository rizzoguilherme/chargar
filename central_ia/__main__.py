"""Interface de terminal para inspeção, execução e retomada da demonstração local."""

import argparse
import hashlib
import json
import logging
import shutil
from pathlib import Path
from uuid import UUID, uuid4

from central_ia.cli_agents import CliAgent, discover_commands
from central_ia.claude_transport import ClaudeRunner
from central_ia.codex_transport import CodexRunner
from central_ia.gemini_transport import GeminiRunner
from central_ia.controller import Controller
from central_ia.local_agent import LocalAgent, ensure_safe
from central_ia.live_proof import read_proof, write_proof
from central_ia.protocol import ProtocolError, Task
from central_ia.store import StateConflict, Store
from central_ia.usage import KINDS, UsageLog
from central_ia.workspace import Workspace, WorkspaceError, _plain
from central_ia.sandbox import DockerVerifier, probe_sandbox, sandbox_proven

ROOT = Path(__file__).resolve().parent.parent
STATE_ROOT = ROOT / ".central-ia"
_LOG = logging.getLogger("central_ia")
_RULE_FILES = (
    "AGENTS.md",
    "skills/secure-coding/SKILL.md",
    "skills/code-review/SKILL.md",
    "skills/task-handoff/SKILL.md",
)


def _unique(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Campo duplicado")
        result[key] = value
    return result


def read_task(path: Path) -> Task:
    """Lê definição limitada do operador, recusando comandos e chaves extras."""
    with path.open("rb") as stream:
        raw = stream.read(16385)
    if len(raw) > 16384:
        raise ValueError("Tarefa acima do limite")
    data = json.loads(raw, object_pairs_hook=_unique)
    if (
        not isinstance(data, dict)
        or set(data) != {"objective", "allowed_files"}
        or not isinstance(data["allowed_files"], list)
    ):
        raise ValueError("Tarefa fora do contrato")
    task = Task(str(uuid4()), data["objective"], tuple(data["allowed_files"]))
    ensure_safe(task.objective)
    return task


def rules_manifest() -> tuple[str, dict[str, object]]:
    """Fornece regras explicitamente e registra hashes sem configurações pessoais."""
    sections, hashes = [], {}
    for name in _RULE_FILES:
        path = ROOT / name
        _plain(path)
        with path.open("rb") as stream:
            raw = stream.read(16385)
        if len(raw) > 16384:
            raise ValueError("Regras acima do limite")
        content = raw.decode("utf-8")
        ensure_safe(content)
        sections.append(name + "\n" + content)
        hashes[name] = hashlib.sha256(raw).hexdigest()
    return "\n\n".join(sections), {
        "rules": hashes,
        "mode": "proposals_only",
        "generated_code_sandbox": "unverified",
        "cli_containment": "unverified",
        "native_sessions": "not_used",
    }


def _blocked_verifier() -> bool:
    raise ValueError("generated_code_sandbox_unverified")


def _code(state: str) -> int:
    return 0 if state == "completed" else 1 if state == "failed" else 2


def _official(name: str, command: tuple[str, ...]) -> CliAgent:
    root = STATE_ROOT / "cli-probes" / name
    _plain(root)
    root.mkdir(parents=True, exist_ok=True)
    runner = {"claude": ClaudeRunner, "codex": CodexRunner, "gemini": GeminiRunner}[name]
    return CliAgent(name, command, runner(command, root))


def _probe_official(name: str, commands: dict[str, tuple[str, ...]]) -> bool:
    if name not in commands:
        _LOG.info("agent=%s status=unavailable code=not_installed", name)
        return False
    command = commands[name]
    reply = _official(name, command).invoke('Retorne somente {"ok":true}. Não use ferramentas.', 60)
    try:
        valid = reply.status == "available" and json.loads(reply.content) == {"ok": True}
    except (TypeError, ValueError):
        valid = False
    if valid:
        write_proof(STATE_ROOT / "agents" / (name + "-proof.json"), command, name=name)
    _LOG.info(
        "agent=%s status=%s code=%s",
        name,
        "available" if valid else reply.status,
        "probe_ok" if valid else reply.error_code or "probe_contract_failed",
    )
    return valid


def _docker_command() -> tuple[str, ...] | None:
    binary = shutil.which("docker.exe")
    return (binary, "--host", "npipe:////./pipe/dockerDesktopLinuxEngine") if binary else None


def main(argv: list[str] | None = None) -> int:
    """Executa comandos; logs operacionais incluem apenas UUID e códigos."""
    parser = argparse.ArgumentParser(description="Primeiro marco de orquestração local")
    commands = parser.add_subparsers(dest="command", required=True)
    check = commands.add_parser("check")
    check.add_argument("--live", action="store_true")
    check.add_argument(
        "--agent", choices=("all", "codex", "claude", "gemini", "verifier"), default="all"
    )
    run = commands.add_parser("run")
    run.add_argument("--task", required=True, type=Path)
    run.add_argument("--tipo", choices=KINDS, default="outro")
    for name in ("resume", "status"):
        command = commands.add_parser(name)
        command.add_argument("--task-id", required=True)
        if name == "resume":
            command.add_argument("--tipo", choices=KINDS, default="outro")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    _LOG.setLevel(logging.INFO)
    try:
        commands_found = discover_commands()
        if args.command == "check":
            for name in ("codex", "claude", "gemini"):
                proven = (
                    name in {"claude", "codex", "gemini"}
                    and name in commands_found
                    and read_proof(
                        STATE_ROOT / "agents" / (name + "-proof.json"),
                        commands_found[name],
                        name=name,
                    )
                )
                _LOG.info(
                    "agent=%s installed=%s status=%s code=%s",
                    name,
                    name in commands_found,
                    "unknown" if proven else "unavailable",
                    "previous_probe_recorded" if proven else "containment_unverified",
                )
            _LOG.info(
                "verifier=%s code=%s",
                "unknown" if sandbox_proven(STATE_ROOT) else "unavailable",
                "previous_probe_recorded"
                if sandbox_proven(STATE_ROOT)
                else "generated_code_sandbox_unverified",
            )
            if args.live:
                if args.agent == "verifier":
                    docker = _docker_command()
                    passed = bool(docker) and probe_sandbox(STATE_ROOT, docker)
                    _LOG.info(
                        "verifier=%s code=%s",
                        "available" if passed else "unavailable",
                        "probe_ok" if passed else "probe_failed",
                    )
                    return 0 if passed else 2
                if args.agent in {"claude", "codex", "gemini"}:
                    return 0 if _probe_official(args.agent, commands_found) else 2
                if args.agent == "all":
                    for name in ("codex", "claude", "gemini"):
                        _probe_official(name, commands_found)
                reply = LocalAgent().invoke('Retorne somente {"ok":true}', 30)
                _LOG.info(
                    "agent=local-coding status=%s code=%s", reply.status, reply.error_code or "ok"
                )
                return 2  # Provas individuais não comprovam o fluxo completo da execução atual.
            return 0  # Inventário concluído; não significa integração disponível.
        _plain(STATE_ROOT)
        if args.command != "run":
            try:
                task_id = str(UUID(args.task_id))
            except ValueError:
                raise ValueError("Identificador inválido") from None
            if not (STATE_ROOT / "state.sqlite3").is_file():
                raise ValueError("Estado ausente")
        _plain(STATE_ROOT / "state.sqlite3")
        store = Store(STATE_ROOT / "state.sqlite3")
        try:
            if args.command == "run":
                task = read_task(args.task)
                store.create(task)
            else:
                task = store.load(task_id)
            if args.command == "status":
                state = store.checkpoint(task.task_id)["state"]
            else:
                root = STATE_ROOT / "tasks" / task.task_id / "workspace"
                _plain(root)
                root.mkdir(parents=True, exist_ok=True)
                workspace = Workspace(root, task.allowed_files)
                rules, manifest = rules_manifest()
                agents = {name: CliAgent(name, command) for name, command in commands_found.items()}
                enabled = []
                for name in ("codex", "claude", "gemini"):
                    if name in commands_found and read_proof(
                        STATE_ROOT / "agents" / (name + "-proof.json"),
                        commands_found[name],
                        name=name,
                    ):
                        agents[name] = _official(name, commands_found[name])
                        manifest[name + "_transport"] = "windows_job_responses_only"
                        if name == "gemini":
                            manifest["gemini_native_history"] = "official_cli_default_not_resumed"
                        enabled.append(name)
                manifest["cli_containment"] = enabled or "unverified"
                agents["local-coding"] = LocalAgent()
                verifier = _blocked_verifier
                docker = _docker_command()
                if docker and sandbox_proven(STATE_ROOT):
                    verifier = DockerVerifier(workspace, STATE_ROOT / "verifier", docker)
                    verifier.reconcile()
                    manifest["generated_code_sandbox"] = "docker_verified_configuration"
                    manifest["acceptance_contract"] = "normalize_spaces_pure_v1"
                    rules += (
                        "\nContrato sintático desta demonstração: módulo com docstring opcional "
                        "e somente def normalize_spaces(text: str) -> str; sem imports, "
                        "decorators, I/O, execução no topo ou introspecção. Use isinstance, "
                        "TypeError e os métodos str.split/join/strip/replace."
                    )
                usage = UsageLog(STATE_ROOT / "usage.sqlite3")
                try:
                    state = Controller(
                        store,
                        workspace,
                        agents,
                        verifier,
                        rules=rules,
                        manifest=manifest,
                        usage=usage,
                        kind=args.tipo,
                    ).run(task)
                finally:
                    usage.close()
            _LOG.info("task_id=%s state=%s", task.task_id, state)
            return _code(state)
        finally:
            store.close()
    except (
        OSError,
        ValueError,
        ProtocolError,
        StateConflict,
        WorkspaceError,
        KeyError,
        TypeError,
        RecursionError,
    ):
        _LOG.error("state=needs_attention code=invalid_input_or_state")
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
