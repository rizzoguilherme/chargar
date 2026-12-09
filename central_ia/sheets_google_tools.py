"""Planilhas Google do dono: leitura direta; sobrescrever células só pelo cartão."""

from __future__ import annotations

import json
import re
from typing import Any
from urllib.parse import quote

from central_ia.google_common import (
    SCOPE_SHEETS,
    GoogleClient,
    google_id,
    load_credentials,
    only_keys,
)
from central_ia.mcp_http_server import Tool

_HOST = "sheets.googleapis.com"
_RANGE = re.compile(r"[\w !:$'.-]{1,100}")
_MAX_ROWS, _MAX_COLS, _MAX_CELL = 20, 20, 500


def _range(arguments: dict[str, Any]) -> str:
    value = arguments.get("intervalo")
    if not isinstance(value, str) or not _RANGE.fullmatch(value):
        raise ValueError("intervalo inválido; use notação A1, por exemplo Aba1!A1:C10")
    return value


class SheetsTools:
    """Só valores (sem fórmulas interpretadas, sem criar ou apagar abas)."""

    def __init__(self, client: GoogleClient) -> None:
        """Cliente já autorizado com o escopo spreadsheets."""
        self._client = client

    def tools(self) -> dict[str, Tool]:
        """Leitura direta; `planilha_google_atualizar` é escrita e vai pelo cartão."""
        ids = {
            "planilha_id": {"type": "string", "maxLength": 128},
            "intervalo": {"type": "string", "maxLength": 100},
        }
        return {
            "planilha_google_ler": Tool(
                "planilha_google_ler",
                "Lê um intervalo A1 de uma Planilha Google do dono. Conteúdo privado.",
                {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["planilha_id", "intervalo"],
                    "properties": ids,
                },
                self.read,
            ),
            "planilha_google_atualizar": Tool(
                "planilha_google_atualizar",
                "SOBRESCREVE células de um intervalo A1 com valores (texto ou número, até 20x20), "
                "após aprovação no cartão.",
                {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["planilha_id", "intervalo", "valores"],
                    "properties": {
                        **ids,
                        "valores": {
                            "type": "array",
                            "maxItems": _MAX_ROWS,
                            "items": {
                                "type": "array",
                                "maxItems": _MAX_COLS,
                                "items": {"type": ["string", "number"]},
                            },
                        },
                    },
                },
                self.update,
            ),
        }

    def read(self, arguments: dict[str, Any]) -> str:
        """Valores do intervalo, no formato exibido."""
        arguments = only_keys(arguments, {"planilha_id", "intervalo"})
        sheet, span = google_id(arguments, "planilha_id"), _range(arguments)
        data = self._client.call(
            "GET", _HOST, f"/v4/spreadsheets/{sheet}/values/{quote(span, safe='!:')}"
        )
        return json.dumps(
            {"intervalo": span, "valores": data.get("values", [])}, ensure_ascii=False
        )

    def update(self, arguments: dict[str, Any]) -> str:
        """Valores brutos (RAW): nada vira fórmula; sem retry."""
        arguments = only_keys(arguments, {"planilha_id", "intervalo", "valores"})
        sheet, span = google_id(arguments, "planilha_id"), _range(arguments)
        rows = arguments.get("valores")
        if (
            not isinstance(rows, list)
            or not 1 <= len(rows) <= _MAX_ROWS
            or any(
                not isinstance(row, list)
                or not 1 <= len(row) <= _MAX_COLS
                or any(
                    isinstance(cell, bool)
                    or not isinstance(cell, (str, int, float))
                    or (isinstance(cell, str) and len(cell) > _MAX_CELL)
                    for cell in row
                )
                for row in rows
            )
        ):
            raise ValueError("valores deve ser lista de até 20 linhas de até 20 textos ou números")
        self._client.call(
            "PUT",
            _HOST,
            f"/v4/spreadsheets/{sheet}/values/{quote(span, safe='!:')}?valueInputOption=RAW",
            {"range": span, "majorDimension": "ROWS", "values": rows},
            write=True,
        )
        return f"planilha atualizada: {sheet} {span}"


def load_sheets_tools(token_file: str) -> dict[str, Tool]:
    """Sem escopo spreadsheets no token, nada é anunciado (não derruba o MCP)."""
    credentials = load_credentials(token_file, SCOPE_SHEETS)
    return SheetsTools(GoogleClient(credentials)).tools() if credentials else {}
