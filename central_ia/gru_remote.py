"""Cliente do trabalhador da GRU: gera os PDFs na outra VM e grava no diretório local."""

from __future__ import annotations

import base64
import binascii
import json
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit

_TIMEOUT = 240.0
_MAX_RESPONSE = 8 * 1024 * 1024


class RemoteGruGenerator:
    """Tem a assinatura de `generate_prepared_pdfs`, já fixada no diretório de saída."""

    def __init__(
        self, url: str, token: str, output_dir: Path, *, timeout: float = _TIMEOUT
    ) -> None:
        """`url` é a base do trabalhador (http/https); o token vai só no cabeçalho."""
        if urlsplit(url).scheme not in {"http", "https"} or not token:
            raise ValueError("GRU_WORKER_URL ou token inválido")
        self._endpoint = url.rstrip("/") + "/gru"
        self._token = token
        self._output_dir = output_dir
        self._timeout = timeout

    def __call__(self, prepared: list[dict[str, str]]) -> list[Path]:
        """Pede o lote ao trabalhador; qualquer falha vira `RuntimeError` sem dados do lote."""
        request = urllib.request.Request(  # noqa: S310 - esquema validado no __init__
            self._endpoint,
            data=json.dumps({"prepared": prepared}).encode("utf-8"),
            headers={"Authorization": f"Bearer {self._token}", "Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(request, timeout=self._timeout) as response:  # noqa: S310
                raw = response.read(_MAX_RESPONSE + 1)
            if len(raw) > _MAX_RESPONSE:
                raise ValueError("resposta grande demais")
            contents = [base64.b64decode(item, validate=True) for item in json.loads(raw)["pdfs"]]
        except (OSError, ValueError, KeyError, TypeError, binascii.Error) as error:
            raise RuntimeError("trabalhador da GRU indisponível ou resposta inválida") from error
        if len(contents) != len(prepared) or any(not c.startswith(b"%PDF") for c in contents):
            raise RuntimeError("trabalhador da GRU devolveu PDFs inválidos")
        self._output_dir.mkdir(parents=True, exist_ok=True)
        paths = [self._output_dir / f"gru-{n}.pdf" for n in range(1, len(contents) + 1)]
        for path, content in zip(paths, contents, strict=True):
            path.write_bytes(content)
        return paths
