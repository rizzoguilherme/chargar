"""Configura o Syncthing local pela API REST (127.0.0.1:8384): roda no PC e na e5 (só biblioteca padrão).

Uso:
  python syncthing_config.py id
  python syncthing_config.py configure --listen tcp://IP:22000 --peer-id ID --peer-name NOME \
      --peer-addr tcp://IP:22000 --folder-path CAMINHO

Sincroniza só entre os dois pares, por IP da Tailscale (sem descoberta global, relays nem NAT), nos dois
sentidos (`sendreceive`). Escreve o `.stignore` do cofre. Não imprime a chave da API.
"""

import argparse
import json
import os
import re
import sys
import urllib.request
from pathlib import Path

FOLDER_ID = "obsidian-central"
STIGNORE = """// Central IA: o que não deve ir de um lado ao outro
.sync-ok
.trash
copilot
.obsidian/workspace.json
.obsidian/workspaces.json
.obsidian/cache
"""
_CONFIGS = (
    Path(os.environ.get("LOCALAPPDATA", "")) / "Syncthing" / "config.xml",
    Path.home() / ".local/state/syncthing/config.xml",
    Path.home() / ".config/syncthing/config.xml",
)
_BASE = "http://127.0.0.1:8384"


def _api_key() -> str:
    """Lê a chave da API do config.xml do Syncthing local."""
    for path in _CONFIGS:
        if path.is_file():
            found = re.search(r"<apikey>([^<]+)</apikey>", path.read_text(encoding="utf-8"))
            if found:
                return found.group(1)
    raise SystemExit("config.xml do Syncthing não encontrado; inicie o Syncthing uma vez")


def _call(method: str, path: str, body: object = None) -> object:
    """Chamada REST com a chave local; devolve o JSON da resposta (ou None se vazia)."""
    data = None if body is None else json.dumps(body).encode()
    request = urllib.request.Request(  # noqa: S310 - URL fixa em loopback
        _BASE + path,
        data,
        {"X-API-Key": _api_key(), "Content-Type": "application/json"},
        method=method,
    )
    with urllib.request.urlopen(request, timeout=30) as response:  # noqa: S310
        raw = response.read()
    return json.loads(raw) if raw else None


def configure(args: argparse.Namespace) -> None:
    """Aplica opções fechadas, o par e a pasta do cofre."""
    me = _call("GET", "/rest/system/status")["myID"]
    config = _call("GET", "/rest/config")
    options = config["options"]
    options.update(
        listenAddresses=[args.listen],
        globalAnnounceEnabled=False,
        localAnnounceEnabled=False,
        relaysEnabled=False,
        natEnabled=False,
        urAccepted=-1,
        startBrowser=False,
    )
    config["gui"]["address"] = "127.0.0.1:8384"
    config["devices"] = [d for d in config["devices"] if d["deviceID"] in {me, args.peer_id}]
    if not any(d["deviceID"] == args.peer_id for d in config["devices"]):
        config["devices"].append(
            {
                "deviceID": args.peer_id,
                "name": args.peer_name,
                "addresses": [args.peer_addr],
                "autoAcceptFolders": False,
            }
        )
    for device in config["devices"]:
        if device["deviceID"] == args.peer_id:
            device["addresses"] = [args.peer_addr]
    folder = Path(args.folder_path)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / ".stignore").write_text(STIGNORE, encoding="utf-8")
    config["folders"] = [
        {
            "id": FOLDER_ID,
            "label": "Obsidian Central",
            "path": str(folder),
            "type": "sendreceive",
            "devices": [{"deviceID": me}, {"deviceID": args.peer_id}],
            "fsWatcherEnabled": True,
            "fsWatcherDelayS": 5,
            "rescanIntervalS": 300,
            "ignorePerms": True,
        }
    ]
    _call("PUT", "/rest/config", config)
    sys.stdout.write(f"configurado: {FOLDER_ID} -> {folder}\n")


def main() -> None:
    """Interpreta os subcomandos `id` e `configure`."""
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("id")
    run = sub.add_parser("configure")
    for name in ("listen", "peer-id", "peer-name", "peer-addr", "folder-path"):
        run.add_argument(f"--{name}", required=True)
    args = parser.parse_args()
    if args.command == "id":
        sys.stdout.write(_call("GET", "/rest/system/status")["myID"] + "\n")
    else:
        configure(args)


if __name__ == "__main__":
    sys.exit(main())
