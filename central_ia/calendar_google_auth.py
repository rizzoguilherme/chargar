"""Consentimento Google Desktop com PKCE e loopback; nunca recebe senha ou imprime tokens.

Referência: https://developers.google.com/identity/protocols/oauth2/native-app
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import hmac
import http.client
import json
import logging
import os
import secrets
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlencode, urlsplit

from central_ia.calendar_google_tools import google_json, google_request
from central_ia.google_common import ALL_SCOPES

SCOPES = " ".join(ALL_SCOPES)

_LOGGER = logging.getLogger(__name__)


def read_client(path: Path) -> dict[str, str]:
    """Lê somente id/segredo de cliente Desktop; ignora endpoints fornecidos pelo arquivo."""
    try:
        raw = path.read_bytes()
        if len(raw) > 16384:
            raise ValueError("arquivo excede limite")
        installed = google_json(raw).get("installed")
    except (OSError, ValueError):
        raise ValueError("não foi possível ler o JSON do cliente Google Desktop") from None
    if not isinstance(installed, dict) or any(
        not isinstance(installed.get(key), str)
        or not installed[key].strip()
        or len(installed[key]) > 4096
        for key in ("client_id", "client_secret")
    ):
        raise ValueError("é necessário um cliente OAuth do tipo Desktop")
    return {key: installed[key] for key in ("client_id", "client_secret")}


def authorization_url(client_id: str, redirect: str, state: str, verifier: str) -> str:
    """URL oficial com PKCE S256 e os escopos autorizados pelo dono (Agenda, Gmail, Drive, Sheets, Tasks)."""
    challenge = (
        base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest())
        .rstrip(b"=")
        .decode("ascii")
    )
    return "https://accounts.google.com/o/oauth2/v2/auth?" + urlencode(
        {
            "client_id": client_id,
            "redirect_uri": redirect,
            "response_type": "code",
            "scope": SCOPES,
            "access_type": "offline",
            "prompt": "consent",
            "state": state,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
        }
    )


def validate_callback(path: str, state: str) -> str:
    """Aceita somente callback esperado e um código ligado ao estado desta execução."""
    parts = urlsplit(path)
    params = parse_qs(parts.query)
    states, codes = params.get("state", []), params.get("code", [])
    if (
        parts.path != "/oauth2callback"
        or len(states) != 1
        or not hmac.compare_digest(states[0].encode(), state.encode())
        or "error" in params
        or len(codes) != 1
        or not codes[0]
        or len(codes[0]) > 4096
    ):
        raise ValueError("retorno de autorização inválido ou recusado")
    return codes[0]


def _output_path(path: Path, repo: Path) -> Path:
    target = path.expanduser().resolve()
    if target.is_relative_to(repo.resolve()):
        raise ValueError("credenciais devem ficar fora do repositório")
    if target.exists():
        raise FileExistsError(
            "arquivo de credenciais já existe; use outro nome para nova autorização"
        )
    return target


def save_credentials(path: Path, credentials: dict[str, Any], repo: Path) -> None:
    """Grava em modo exclusivo e 0600, fora do repo; no Windows herda ACL da pasta privada."""
    target = _output_path(path, repo)
    target.parent.mkdir(parents=True, exist_ok=True)
    descriptor = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
        json.dump(credentials, stream)
        stream.write("\n")


def authorize(client_file: Path, token_file: Path, repo: Path) -> None:
    """Espera consentimento humano por até cinco minutos e salva somente refresh token."""
    target = _output_path(token_file, repo)
    client = read_client(client_file)
    verifier, state = secrets.token_urlsafe(64), secrets.token_urlsafe(32)
    result: dict[str, str] = {}

    class Callback(BaseHTTPRequestHandler):
        def setup(self) -> None:
            """Impede um cliente local ocioso de prender a espera de consentimento."""
            self.request.settimeout(5)
            super().setup()

        def do_GET(self) -> None:
            """Captura código sem registrar caminho, cabeçalho ou conteúdo da solicitação."""
            try:
                result["code"] = validate_callback(self.path, state)
                status, message = 200, b"Autorizacao recebida. Volte ao terminal."
            except ValueError:
                status, message = 400, b"Retorno invalido. Volte ao terminal."
            self.send_response(status)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(message)))
            self.end_headers()
            self.wfile.write(message)

        def log_message(self, format: str, *args: object) -> None:
            """Não registra código OAuth nem URL de retorno."""

    with HTTPServer(("127.0.0.1", 0), Callback) as server:
        server.timeout = 1
        redirect = f"http://127.0.0.1:{server.server_port}/oauth2callback"
        _LOGGER.warning(
            "Abra no navegador e autorize sua própria agenda:\n%s",
            authorization_url(client["client_id"], redirect, state, verifier),
        )
        deadline = time.monotonic() + 300
        while "code" not in result and time.monotonic() < deadline:
            server.handle_request()
    if "code" not in result:
        raise ValueError("autorização não recebida em cinco minutos; nenhum token salvo")
    try:
        status, raw = google_request(
            "oauth2.googleapis.com",
            "/token",
            urlencode(
                {
                    **client,
                    "code": result["code"],
                    "code_verifier": verifier,
                    "grant_type": "authorization_code",
                    "redirect_uri": redirect,
                }
            ).encode(),
            {"Content-Type": "application/x-www-form-urlencoded"},
        )
    except (OSError, http.client.HTTPException):
        raise ValueError("falha de rede ao concluir autorização; nenhum token salvo") from None
    if status != 200:
        raise ValueError("Google recusou a autorização; nenhum token salvo")
    response = google_json(raw)
    refresh = response.get("refresh_token")
    if not isinstance(refresh, str) or not refresh or len(refresh) > 4096:
        raise ValueError("Google não concedeu acesso offline; nenhum token salvo")
    if set(str(response.get("scope", SCOPES)).split()) != set(ALL_SCOPES):
        raise ValueError(
            "Google não concedeu exatamente os escopos solicitados; nenhum token salvo"
        )
    save_credentials(target, {**client, "refresh_token": refresh, "scope": SCOPES}, repo)
    _LOGGER.warning("Autorização salva em arquivo privado. Nada foi criado nem enviado.")


def main() -> None:
    """Executa setup manual; erros nunca incluem conteúdo do JSON ou do token."""
    parser = argparse.ArgumentParser(
        description="Autorizar criação Google Agenda diretamente no PC"
    )
    parser.add_argument("--client-file", type=Path, required=True)
    parser.add_argument(
        "--token-file", type=Path, default=Path.home() / ".oci" / "keys" / "agenda_google.json"
    )
    args = parser.parse_args()
    logging.basicConfig(level=logging.WARNING, format="%(message)s")
    try:
        authorize(args.client_file, args.token_file, Path(__file__).resolve().parents[1])
    except (ValueError, OSError) as error:
        _LOGGER.error("Configuração não concluída: %s", error)
        raise SystemExit(1) from None


if __name__ == "__main__":
    main()
