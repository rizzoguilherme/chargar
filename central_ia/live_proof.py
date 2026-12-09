"""Evidência local mínima de probe explícito, invalidada por mudança de binário ou argv."""

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

from central_ia.cli_agents import CliAgent
from central_ia.workspace import _plain


def _identity(command: tuple[str, ...], name: str) -> dict[str, object]:
    executable = Path(command[0])
    _plain(executable)
    with executable.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    arguments = json.dumps(CliAgent(name, command)._arguments()).encode("utf-8")
    identity = {
        "schema_version": 1,
        "executable_sha256": digest,
        "arguments_sha256": hashlib.sha256(arguments).hexdigest(),
        "mode": "responses_only",
        "transport": "windows_job",
    }
    if name == "gemini":
        if len(command) != 2:
            raise ValueError("invalid_gemini_entrypoint")
        entry = Path(command[1])
        _plain(entry)
        digest = hashlib.sha256()
        total = 0
        files = sorted(entry.parent.rglob("*.js"))
        if entry not in files or len(files) > 2048:
            raise ValueError("invalid_gemini_bundle")
        for path in files:
            _plain(path)
            total += path.stat().st_size
            if total > 536870912:
                raise ValueError("gemini_bundle_too_large")
            digest.update(path.relative_to(entry.parent).as_posix().encode("utf-8") + b"\0")
            with path.open("rb") as stream:
                digest.update(hashlib.file_digest(stream, "sha256").digest())
        identity["bundle_sha256"] = digest.hexdigest()
        with Path(__file__).with_name("gemini_transport.py").open("rb") as stream:
            identity["transport_sha256"] = hashlib.file_digest(stream, "sha256").hexdigest()
    return identity


def write_proof(path: Path, command: tuple[str, ...], *, name: str = "claude") -> None:
    """Registra só hashes e metadados após resposta sintética validada pelo chamador."""
    _plain(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = _identity(command, name) | {"verified_at": datetime.now(timezone.utc).isoformat()}
    path.write_text(json.dumps(payload), encoding="utf-8")


def read_proof(path: Path, command: tuple[str, ...], *, name: str = "claude") -> bool:
    """Uma prova antiga não atesta login atual; o runner revalida auth e política."""
    try:
        _plain(path)
        with path.open("rb") as stream:
            raw = stream.read(4097)
        if len(raw) > 4096:
            return False
        data = json.loads(raw)
        expected = _identity(command, name)
        if not isinstance(data, dict) or set(data) != set(expected) | {"verified_at"}:
            return False
        datetime.fromisoformat(data["verified_at"])
        return all(data[key] == value for key, value in expected.items())
    except (OSError, ValueError, KeyError, TypeError):
        return False
