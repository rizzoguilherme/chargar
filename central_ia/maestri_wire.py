"""HTTPS do Wire com pin SPKI antes do Bearer; usado somente pela ponte do PC."""

from __future__ import annotations

import base64
import hashlib
import hmac
import http.client
import ipaddress
import json
import re
import ssl
from collections.abc import Mapping
from pathlib import Path
from typing import Any

_MAX_BYTES = 1024 * 1024
OFF = "Wire do Maestri desligado"
FORBIDDEN = "Wire recusou: papel sem permissão"


class WireError(Exception):
    """Falha sanitizada, sem token, URL ou corpo remoto."""


class WireClient:
    """Cliente de rotas Wire; não implementa pareamento nem redirecionamentos."""

    def __init__(self, host: str, token: str, fingerprint: str, *, port: int = 7434) -> None:
        """Exige IP literal, token hexadecimal e hash SHA-256 SPKI confiável."""
        ipaddress.ip_address(host)
        if "%" in host or not 1 <= port <= 65535 or not re.fullmatch(r"[a-f0-9]{64}", token):
            raise ValueError("configuração Wire inválida")
        pin = fingerprint.replace(":", "").strip()
        try:
            self._pin = (
                bytes.fromhex(pin) if len(pin) == 64 else base64.b64decode(pin, validate=True)
            )
        except ValueError:
            raise ValueError("fingerprint Wire inválido") from None
        if len(self._pin) != 32:
            raise ValueError("fingerprint Wire inválido")
        self._host, self._port, self._token = host, port, token

    def request(self, method: str, path: str, body: dict[str, Any] | None = None) -> dict[str, Any]:
        """JSON limitado, timeout fixo, erros sem conteúdo; nunca repete mutação."""
        if (
            method not in {"GET", "POST"}
            or not path.startswith("/api/")
            or "\r" in path
            or "\n" in path
        ):
            raise WireError("rota Wire inválida")
        # O pin substitui a CA para o certificado autoassinado, antes de qualquer HTTP.
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE
        connection = http.client.HTTPSConnection(self._host, self._port, timeout=5, context=context)
        try:
            from cryptography import x509
            from cryptography.hazmat.primitives import serialization

            connection.connect()
            certificate = x509.load_der_x509_certificate(
                connection.sock.getpeercert(binary_form=True)
            )
            spki = certificate.public_key().public_bytes(
                serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
            )
            if not hmac.compare_digest(hashlib.sha256(spki).digest(), self._pin):
                raise WireError("certificado Wire não confere")
            connection.sock.settimeout(10)
            connection.request(
                method,
                path,
                body=json.dumps(body).encode() if body is not None else None,
                headers={
                    "Authorization": f"Bearer {self._token}",
                    "Content-Type": "application/json",
                },
            )
            response = connection.getresponse()
            raw = response.read(_MAX_BYTES + 1)
            if response.status in {401, 503}:
                raise WireError(OFF)
            if response.status == 403:
                raise WireError(FORBIDDEN)
            if response.status != 200 or len(raw) > _MAX_BYTES:
                raise WireError("resposta Wire inválida")
            data = json.loads(raw)
            if not isinstance(data, dict):
                raise WireError("resposta Wire inválida")
            return data
        except (OSError, http.client.HTTPException, ImportError):
            raise WireError(OFF) from None
        except (ValueError, UnicodeError):
            raise WireError("resposta Wire inválida") from None
        finally:
            connection.close()


def load_wire(environ: Mapping[str, str]) -> WireClient | None:
    """Sem configuração/token válido, mantém a função desligada sem ler outros dados."""
    try:
        host = environ.get("MAESTRI_WIRE_HOST", "").strip()
        if not host:
            return None
        token = (
            Path(environ.get("MAESTRI_WIRE_TOKEN_FILE", ".env/maestri-wire.token"))
            .read_text(encoding="utf-8")
            .strip()
        )
        pin = environ.get("MAESTRI_WIRE_FINGERPRINT", "").strip()
        if not pin:
            pin = (
                Path(environ.get("MAESTRI_WIRE_FINGERPRINT_FILE", ".env/maestri-wire.sha256"))
                .read_text(encoding="utf-8")
                .strip()
            )
        return WireClient(host, token, pin, port=int(environ.get("MAESTRI_WIRE_PORT", "7434")))
    except (OSError, ValueError, UnicodeError):
        return None
