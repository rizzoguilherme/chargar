"""Provisiona só os dois gateways na e5; chave privada chega pela entrada padrão."""

from __future__ import annotations

import json
import os
import secrets
import shutil
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from central_ia.mcp_client import read_token_file


def _write(path: Path, content: str) -> None:
    fd, temporary = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            os.chmod(temporary, 0o600)
            stream.write(content + "\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def configure(root: Path, additions: list[dict[str, Any]], brave_key: str) -> None:
    """Valida antes de gravar; não rotaciona tokens ou sobrescreve entradas existentes."""
    if not 16 <= len(brave_key) <= 512 or any(not 33 <= ord(c) <= 126 for c in brave_key):
        raise ValueError("chave Brave com formato inválido")
    folder = root / ".env"
    config = folder / "mcp-servers.json"
    try:
        entries = json.loads(config.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise ValueError("configuração MCP ausente ou inválida") from None
    if not isinstance(entries, list) or any(not isinstance(e, dict) for e in entries):
        raise ValueError("configuração MCP inválida")
    pending = []
    for entry in additions:
        found = [e for e in entries if e.get("name") == entry["name"]]
        if found and found != [entry]:
            raise ValueError("entrada MCP já existente difere; compare antes de instalar")
        if not found:
            pending.append(entry)
    for name in ("headroom", "brave"):
        token = folder / f"mcp_{name}.key"
        if token.exists():
            read_token_file(str(token))
    folder.chmod(0o700)
    for name in ("headroom", "brave"):
        token = folder / f"mcp_{name}.key"
        if not token.exists():
            _write(token, secrets.token_hex(32))
        token.chmod(0o600)
    _write(folder / "brave.key", brave_key)
    env = folder / "brave-budget.env"
    if not env.exists():
        _write(env, "BRAVE_MONTHLY_CENTS=100\nBRAVE_REQUEST_MICRO_USD=5000")
    env.chmod(0o600)
    if pending:
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        backup = config.with_name(config.name + ".bak-" + stamp)
        shutil.copy2(config, backup)
        backup.chmod(0o600)
        _write(config, json.dumps(entries + pending, ensure_ascii=False, indent=2))
    (root / "var").mkdir(mode=0o700, exist_ok=True)


if __name__ == "__main__":
    try:
        root = Path.cwd()
        configure(
            root,
            json.loads((root / "deploy/mcp-gateways-e5.example.json").read_text(encoding="utf-8")),
            sys.stdin.read().strip(),
        )
    except Exception:
        raise SystemExit(
            "Falha no provisionamento; configuração/credenciais devem ser conferidas."
        ) from None
