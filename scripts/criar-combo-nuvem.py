"""O dono executa na e5: cria apenas o combo nuvem via API administrativa local."""

import argparse
import http.client
import json
import logging
import os
from pathlib import Path

from nuvem_common import DEFAULT_PROVIDERS, combo_payload

_LOGGER = logging.getLogger(__name__)


def create(providers: list[str], key_file: Path) -> None:
    """Lê chave com escopo manage e cria o combo; erros nunca mostram corpo ou credencial."""
    payload = combo_payload(providers)
    try:
        key = key_file.read_text(encoding="utf-8").strip()
    except (OSError, UnicodeError):
        raise ValueError("Não foi possível ler o arquivo da chave admin") from None
    if not 16 <= len(key) <= 512 or any(ord(c) < 33 or ord(c) > 126 for c in key):
        raise ValueError("Formato da chave admin inválido")
    connection = http.client.HTTPConnection("127.0.0.1", 20128, timeout=30)
    try:
        connection.request(
            "POST",
            "/api/combos",
            body=json.dumps(payload),
            headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
        )
        response = connection.getresponse()
        if response.status != 201:
            raise ValueError(
                f"Combo não criado (HTTP {response.status}); confira versão e escopo manage"
            )
    except (OSError, http.client.HTTPException):
        raise ValueError("Não foi possível falar com a API admin local") from None
    finally:
        connection.close()


def main() -> None:
    """Cria somente quando o dono fornece arquivo admin e confirma o plano gratuito da conta."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--provedores", nargs="+", choices=DEFAULT_PROVIDERS, default=list(DEFAULT_PROVIDERS)
    )
    parser.add_argument("--contas-gratuitas-verificadas", action="store_true", required=True)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO)
    path = os.environ.get("OMNIROUTE_ADMIN_KEY_FILE", "")
    if not path:
        parser.error("Defina OMNIROUTE_ADMIN_KEY_FILE (arquivo com a chave, nunca o valor)")
    try:
        create(args.provedores, Path(path))
    except ValueError as error:
        parser.exit(1, f"{error}\n")
    _LOGGER.info("Combo mcp-codemode-nuvem criado; nenhum combo existente foi alterado")


if __name__ == "__main__":
    main()
