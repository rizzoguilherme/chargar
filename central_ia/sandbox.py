"""Aceitação fora do host com contêiner inspecionado, sem rede ou volumes graváveis."""

import json
import hashlib
import ast
import subprocess
import time
from collections.abc import Callable
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4
from datetime import datetime, timezone

from central_ia.local_agent import ensure_safe
from central_ia.windows_process import WindowsRunner
from central_ia.workspace import Workspace, _plain

_CASES = ["", "   ", "  um\t dois\ntrês  ", "já normal", None, 42, [], {"bytes": "746578746f"}]
_EXPECTED = [
    {"value": ""},
    {"value": ""},
    {"value": "um dois três"},
    {"value": "já normal"},
    *[{"error": "TypeError"}] * 4,
]

_PROBE_SOURCE = """import os,socket
from pathlib import Path
assert os.getuid()==65534
assert not Path('/var/run/docker.sock').exists()
assert int(next(line.split(':')[1].strip() for line in Path('/proc/self/status').read_text().splitlines() if line.startswith('CapEff:')),16)==0
for target in ['/task/transform.py','/acceptance/invoke_transform.py','/tmp/central-ia-probe']:
    try:
        with open(target,'a') as stream:
            stream.write('unexpected')
    except OSError:
        pass
    else:
        raise RuntimeError('write_not_blocked')
try:
    socket.create_connection(('192.0.2.1',9),timeout=0.2)
except OSError:
    pass
else:
    raise RuntimeError('network_not_blocked')
def normalize_spaces(text: str) -> str:
    if not isinstance(text,str):
        raise TypeError('texto necessario')
    return ' '.join(text.split())
"""


def _proof_identity() -> dict[str, object]:
    root = Path(__file__).resolve().parents[1]
    names = (
        "central_ia/sandbox.py",
        "examples/acceptance/invoke_transform.py",
        "examples/acceptance/test_transform.py",
    )
    hashes = {}
    for name in names:
        _plain(root / name)
        hashes[name] = hashlib.sha256((root / name).read_bytes()).hexdigest()
    return {"schema_version": 1, "image": DockerVerifier.IMAGE, "files": hashes}


def sandbox_proven(state_root: Path) -> bool:
    """Confere evidência local; cada execução ainda inspeciona a configuração real."""
    path = state_root / "agents/verifier-proof.json"
    try:
        _plain(path)
        with path.open("rb") as stream:
            raw = stream.read(4097)
        if len(raw) > 4096:
            return False
        data = json.loads(raw)
        expected = _proof_identity()
        return (
            isinstance(data, dict)
            and set(data) == set(expected) | {"verified_at"}
            and all(data[key] == value for key, value in expected.items())
        )
    except (OSError, ValueError, TypeError):
        return False


def probe_sandbox(state_root: Path, command: tuple[str, ...]) -> bool:
    """Testa restrições com código sintético e registra hashes somente após aprovação."""
    _plain(state_root)
    state_root.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=state_root, prefix="sandbox-probe-") as folder:
        root = Path(folder)
        (root / "transform.py").write_text(_PROBE_SOURCE, encoding="utf-8")
        workspace = Workspace(root, ("transform.py",))
        verifier = DockerVerifier(workspace, state_root / "verifier", command)
        _plain(verifier.state_root)
        verifier.state_root.mkdir(parents=True, exist_ok=True)
        verifier.reconcile()
        acceptance = Path(__file__).resolve().parents[1] / "examples/acceptance"
        _plain(acceptance / "invoke_transform.py")
        # Probe é código confiável do operador; propostas de tarefa passam pela fronteira AST.
        if not verifier._verify(root, acceptance):
            return False
    path = state_root / "agents/verifier-proof.json"
    _plain(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(_proof_identity() | {"verified_at": datetime.now(timezone.utc).isoformat()}),
        encoding="utf-8",
    )
    return True


class SandboxError(ValueError):
    """Sandbox indisponível ou término não confirmado; nenhuma saída bruta incluída."""


def _source_matches(actual: str, expected: Path) -> bool:
    path = expected.absolute().as_posix()
    variants = {path.casefold()}
    if expected.drive:
        drive_path = expected.drive[0].lower() + path[2:]
        variants.update(
            {"/run/desktop/mnt/host/" + drive_path.casefold(), "/host_mnt/" + drive_path.casefold()}
        )
    return actual.replace("\\", "/").casefold() in variants


def _candidate_allowed(source: str) -> bool:
    """Fronteira sintática da demonstração: uma função pura, sem imports ou I/O."""
    try:
        tree = ast.parse(source)
        body = list(tree.body)
        if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant):
            if isinstance(body[0].value.value, str):
                body.pop(0)
        if len(body) != 1 or not isinstance(body[0], ast.FunctionDef):
            return False
        function = body[0]
        args = function.args
        if (
            function.name != "normalize_spaces"
            or function.decorator_list
            or args.defaults
            or args.kw_defaults
            or args.kwonlyargs
            or args.posonlyargs
            or args.vararg
            or args.kwarg
            or len(args.args) != 1
            or args.args[0].arg != "text"
            or not isinstance(args.args[0].annotation, ast.Name)
            or args.args[0].annotation.id != "str"
            or not isinstance(function.returns, ast.Name)
            or function.returns.id != "str"
        ):
            return False
        allowed = (
            ast.FunctionDef,
            ast.arguments,
            ast.arg,
            ast.Name,
            ast.Load,
            ast.Store,
            ast.Constant,
            ast.Expr,
            ast.If,
            ast.Return,
            ast.Raise,
            ast.Call,
            ast.Attribute,
            ast.Compare,
            ast.Is,
            ast.IsNot,
            ast.Eq,
            ast.NotEq,
            ast.UnaryOp,
            ast.Not,
            ast.BoolOp,
            ast.And,
            ast.Or,
            ast.Assign,
            ast.AnnAssign,
            ast.keyword,
        )
        for node in ast.walk(function):
            if not isinstance(node, allowed) or (
                isinstance(node, ast.FunctionDef) and node is not function
            ):
                return False
            if isinstance(node, ast.Name) and node.id.startswith("__"):
                return False
            if isinstance(node, ast.Attribute) and node.attr not in {
                "split",
                "join",
                "strip",
                "replace",
            }:
                return False
            if isinstance(node, ast.Call):
                if isinstance(node.func, ast.Name) and node.func.id not in {
                    "isinstance",
                    "str",
                    "TypeError",
                }:
                    return False
                if not isinstance(node.func, (ast.Name, ast.Attribute)):
                    return False
        return True
    except (SyntaxError, ValueError, RecursionError):
        return False


class DockerVerifier:
    """Verifica somente a demonstração transform.py, com imagem local fixa e sem pull."""

    IMAGE = "sha256:f179b139e120666eb9ca0fb4af0cfd12a8872f4e1b7bde25f53f099527a5f0aa"

    def __init__(
        self,
        workspace: Workspace,
        state_root: Path,
        command: tuple[str, ...],
        *,
        process_factory: Callable[..., object] = WindowsRunner,
    ) -> None:
        """Recebe recursos do operador; tarefa e modelo não podem configurar Docker."""
        self.workspace, self.state_root, self.command = workspace, state_root.absolute(), command
        self.process_factory = process_factory

    def __call__(self) -> bool:
        """Compara resultados no host; nunca importa a proposta no processo controlador."""
        if self.workspace.allowed_files != ("transform.py",):
            raise SandboxError("unsupported_acceptance_contract")
        _plain(self.state_root)
        self.state_root.mkdir(parents=True, exist_ok=True)
        self.reconcile()
        content = self.workspace.contents()["transform.py"]
        ensure_safe(content or "")
        if not content or not _candidate_allowed(content):
            return False
        acceptance = Path(__file__).resolve().parents[1] / "examples/acceptance"
        _plain(acceptance / "invoke_transform.py")
        with TemporaryDirectory(dir=self.state_root, prefix="verification-") as folder:
            staging = Path(folder)
            (staging / "transform.py").write_text(content or "", encoding="utf-8")
            return self._verify(staging, acceptance)

    def _verify(self, staging: Path, acceptance: Path) -> bool:
        deadline = time.monotonic() + 26  # Reservar limpeza fora da execução do código.
        container = None
        nonce = uuid4().hex
        name = "central-ia-" + nonce
        marker = self.state_root / "pending" / (nonce + ".json")
        _plain(marker)
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.write_text(json.dumps({"name": name, "nonce": nonce}), encoding="utf-8")

        def invoke(args: tuple[str, ...], data: str = "", cap: float = 5) -> object:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise SandboxError("verification_timeout")
            return self._command(args, data, min(cap, remaining))

        try:
            if any("," in str(path) for path in (staging, acceptance)):
                raise SandboxError("unsupported_mount_path")
            create = (
                *self.command,
                "create",
                "--pull=never",
                "--name",
                name,
                "--label",
                "central-ia.verification=" + nonce,
                "--network",
                "none",
                "--read-only",
                "--cap-drop",
                "ALL",
                "--security-opt",
                "no-new-privileges:true",
                "--pids-limit",
                "32",
                "--memory",
                "128m",
                "--cpus",
                "1",
                "--user",
                "65534:65534",
                "--log-driver",
                "none",
                "--no-healthcheck",
                "--interactive",
                "--entrypoint",
                "python",
                "--mount",
                f"type=bind,source={staging},target=/task,readonly",
                "--mount",
                f"type=bind,source={acceptance},target=/acceptance,readonly",
                self.IMAGE,
                "-I",
                "-B",
                "/acceptance/invoke_transform.py",
            )
            created = invoke(create)
            candidate = created.stdout.strip()
            if (
                created.returncode
                or len(candidate) != 64
                or any(c not in "0123456789abcdef" for c in candidate)
            ):
                raise SandboxError("container_create_failed")
            container = candidate
            inspected = invoke((*self.command, "inspect", "--format", "{{json .}}", container))
            if inspected.returncode:
                raise SandboxError("container_inspect_failed")
            self._validate(json.loads(inspected.stdout), staging, acceptance)
            result = invoke(
                (*self.command, "start", "--attach", "--interactive", container),
                json.dumps(_CASES, ensure_ascii=False),
                26,
            )
            if result.returncode in {125, 126, 127}:
                raise SandboxError("container_execution_failed")
            if result.returncode:
                return False
            try:
                return json.loads(result.stdout) == _EXPECTED
            except (ValueError, TypeError):
                return False
        except (OSError, subprocess.TimeoutExpired) as error:
            raise SandboxError("sandbox_transport_failed") from error
        finally:
            self._cleanup(marker)

    def reconcile(self) -> None:
        """Recupera recursos por identidade persistida antes de criar outra verificação."""
        pending = self.state_root / "pending"
        _plain(pending)
        if pending.is_dir():
            for marker in pending.glob("*.json"):
                self._cleanup(marker)

    def _cleanup(self, marker: Path) -> None:
        try:
            _plain(marker)
            with marker.open("rb") as stream:
                raw = stream.read(1025)
            if len(raw) > 1024:
                raise SandboxError("container_identity_invalid")
            identity = json.loads(raw)
            nonce = identity["nonce"]
            if (
                set(identity) != {"name", "nonce"}
                or not isinstance(nonce, str)
                or len(nonce) != 32
                or any(c not in "0123456789abcdef" for c in nonce)
                or identity["name"] != "central-ia-" + nonce
                or marker.stem != nonce
            ):
                raise SandboxError("container_identity_invalid")
            listing = (
                *self.command,
                "ps",
                "--all",
                "--quiet",
                "--no-trunc",
                "--filter",
                "label=central-ia.verification=" + nonce,
                "--filter",
                "name=^/" + identity["name"] + "$",
            )
            first = self._command(listing, "", 2)
            ids = first.stdout.split()
            if (
                first.returncode
                or len(ids) > 1
                or any(
                    len(value) != 64 or any(c not in "0123456789abcdef" for c in value)
                    for value in ids
                )
            ):
                raise SandboxError("container_cleanup_unconfirmed")
            if ids:
                try:
                    self._command((*self.command, "rm", "--force", ids[0]), "", 2)
                except (OSError, ValueError, subprocess.TimeoutExpired):
                    pass  # A listagem seguinte ainda deve comprovar ausência.
                last = self._command(listing, "", 2)
                if last.returncode or last.stdout.strip():
                    raise SandboxError("container_cleanup_unconfirmed")
            marker.unlink()
        except (OSError, ValueError, KeyError, TypeError, subprocess.TimeoutExpired):
            raise SandboxError("container_cleanup_unconfirmed") from None

    def _command(self, args: tuple[str, ...], data: str, timeout: float) -> object:
        return self.process_factory(args, self.state_root)(
            args, input=data, timeout=timeout, shell=False
        )

    def _validate(self, info: dict[str, object], staging: Path, acceptance: Path) -> None:
        try:
            host, config, mounts = info["HostConfig"], info["Config"], info["Mounts"]
            valid = (
                info["Image"] == self.IMAGE
                and host["NetworkMode"] == "none"
                and host["ReadonlyRootfs"] is True
                and host["Privileged"] is False
                and host["CapDrop"] == ["ALL"]
                and host["PidsLimit"] == 32
                and host["Memory"] == 134217728
                and host["NanoCpus"] == 1000000000
                and "no-new-privileges:true" in host["SecurityOpt"]
                and not host.get("Devices")
                and host["LogConfig"]["Type"] == "none"
                and config["User"] == "65534:65534"
                and config["Entrypoint"] == ["python"]
                and config["Cmd"] == ["-I", "-B", "/acceptance/invoke_transform.py"]
                and len(mounts) == 2
            )
            allowed = {"/task": staging, "/acceptance": acceptance}
            for mount in mounts:
                valid = (
                    valid
                    and mount["Type"] == "bind"
                    and mount["RW"] is False
                    and mount["Destination"] in allowed
                    and _source_matches(mount["Source"], allowed[mount["Destination"]])
                )
            valid = valid and {mount["Destination"] for mount in mounts} == set(allowed)
            for item in config.get("Env", []):
                key, _, value = item.partition("=")
                sensitive = (
                    bool({"TOKEN", "PASSWORD", "SECRET"} & set(key.upper().split("_")))
                    or "API_KEY" in key.upper()
                )
                if value and sensitive:
                    valid = False
            if not valid:
                raise SandboxError("container_policy_mismatch")
        except (KeyError, TypeError, AttributeError):
            raise SandboxError("container_policy_invalid") from None
