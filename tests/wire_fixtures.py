"""Fixtures compartilhadas do Wire falso; nenhuma conexão ao Maestri real."""

import hashlib
import json
import ssl
import threading
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest


@pytest.fixture
def fake_wire(tmp_path):
    """TLS de teste com chave efêmera e respostas configuráveis."""
    pytest.importorskip("cryptography", reason="instale o extra wire para os testes TLS")
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.x509.oid import NameOID

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "wire-test")])
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(datetime.now(UTC) - timedelta(minutes=1))
        .not_valid_after(datetime.now(UTC) + timedelta(days=1))
        .sign(key, hashes.SHA256())
    )
    cert_file, key_file = tmp_path / "test.pem", tmp_path / "test.key"
    cert_file.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    key_file.write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    pin = hashlib.sha256(
        key.public_key().public_bytes(
            serialization.Encoding.DER,
            serialization.PublicFormat.SubjectPublicKeyInfo,
        )
    ).hexdigest()
    routes, seen = {}, []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.respond()

        def do_POST(self):
            self.respond()

        def respond(self):
            raw = self.rfile.read(int(self.headers.get("Content-Length", 0)))
            seen.append((self.command, self.path, self.headers.get("Authorization"), raw))
            status, value = routes.get((self.command, self.path), (404, {}))
            data = value if isinstance(value, bytes) else json.dumps(value).encode()
            self.send_response(status)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *args):
            pass

    @contextmanager
    def serve():
        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        tls.load_cert_chain(cert_file, key_file)
        server.socket = tls.wrap_socket(server.socket, server_side=True)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield server.server_port, pin, routes, seen
        finally:
            server.shutdown()
            server.server_close()
            thread.join(3)

    return serve


WS = "11111111-1111-1111-1111-111111111111"
TERMINAL = "22222222-2222-2222-2222-222222222222"


@pytest.fixture
def policy(tmp_path, fake_wire):
    from central_ia.maestri_wire import WireClient
    from central_ia.wire_sessions import WireSessions

    root = tmp_path / "work"
    root.mkdir()
    names, roots, commands = (tmp_path / p for p in ("names", "roots", "commands"))
    names.write_text("Seguro\n", encoding="utf-8")
    roots.write_text(str(root), encoding="utf-8")
    command = "claude --permission-mode default --model sonnet"
    commands.write_text(json.dumps({"Seguro": command}), encoding="utf-8")
    with fake_wire() as (port, pin, routes, seen):
        routes["GET", "/api/info"] = (
            200,
            {
                "protocolVersion": 1,
                "role": "owner",
                "capabilities": ["feedSnapshots", "terminalChat"],
            },
        )
        routes["GET", "/api/workspaces"] = (200, {"workspaces": [{"id": WS}]})
        card = {"id": TERMINAL, "name": "Seguro", "agentType": "claude", "status": "idle"}
        routes["GET", f"/api/workspaces/{WS}/feed"] = (
            200,
            {"items": [{"kind": "terminal", "terminal": card}]},
        )
        settings = {"command": command, "workingDirectory": str(root)}
        routes["GET", f"/api/terminals/{TERMINAL}/settings"] = (200, settings)
        routes["GET", "/api/agent-presets"] = (200, {"presets": []})
        routes["GET", f"/api/terminals/{TERMINAL}/chat"] = (
            200,
            {
                "entries": [
                    {"role": "user", "text": "não mostrar"},
                    {"role": "agent", "text": "Resposta"},
                ],
            },
        )
        for action in ("prompt", "reject", "kill", "approve"):
            routes["POST", f"/api/terminals/{TERMINAL}/{action}"] = (200, {"ok": True})
        sessions = WireSessions(
            WireClient("127.0.0.1", "a" * 64, pin, port=port), names, roots, commands
        )
        yield sessions, settings, card, routes, seen
