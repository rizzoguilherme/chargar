"""Leitor somente leitura da tabela `call_logs` do OmniRoute, só com colunas de resumo."""

import re
import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path


class GatewayLogError(Exception):
    """Erro ao acessar os logs do gateway (arquivo ausente, bloqueado, coluna inexistente)."""


@dataclass(frozen=True)
class GatewayCall:
    """
    Representa uma chamada registrada pelo gateway OmniRoute.

    Atributos:
      call_id: Identificador da chamada.
      timestamp: Hora da execução (UTC).
      model: Modelo de IA utilizado.
      provider: Nome do provedor.
      combo_name: Nome do combo, se aplicado.
      combo_step: Etapa do combo; None se não aplicável.
      status: Código HTTP de retorno.
      error_type: Tipo de erro (ou None).
      duration_ms: Duração em milissegundos.
      tokens_in: Tokens de entrada.
      tokens_out: Tokens de saída.
    """

    call_id: str
    timestamp: datetime
    model: str
    provider: str
    combo_name: str | None
    combo_step: int | None
    status: int
    error_type: str | None
    duration_ms: int
    tokens_in: int
    tokens_out: int

    @property
    def is_failure(self) -> bool:
        """True se o status indica falha (>= 400)."""
        return self.status >= 400

    @property
    def is_fallback(self) -> bool:
        """True se a chamada pertence a uma etapa > 1 de combo."""
        return self.combo_step is not None and self.combo_step > 1


def _validate_datetime(dt: datetime) -> None:
    """
    Garante que o objeto `datetime` possua fuso horário e esse fuso não seja nulo.
    """
    if dt.tzinfo is None or dt.tzinfo.utcoffset(dt) is None:
        raise ValueError("Datas devem ser timezone-aware UTC")


def read_gateway_calls(
    db_path: Path,
    since: datetime,
    until: datetime,
) -> list[GatewayCall]:
    """
    Leitura de chamadas do gateway entre `since` (incluindo) e `until` (excluindo).

    Parâmetros:
      db_path: Caminho do arquivo SQLite de logs.
      since: Limite inferior do intervalo (UTC, timezone-aware).
      until: Limite superior do intervalo (UTC, timezone-aware).

    Retorna:
      Lista ordenada de objetos `GatewayCall`.

    Exceções:
      ValueError: quando alguma data não possui fuso horário.
      GatewayLogError: arquivo ausente, falha de acesso ou coluna faltante.
    """

    _validate_datetime(since)
    _validate_datetime(until)

    if not db_path.is_file():
        raise GatewayLogError("Arquivo de log não encontrado")

    uri = f"file:{db_path.as_posix()}?mode=ro"

    since_str = since.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    until_str = until.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.000Z")

    query = (
        "SELECT id, timestamp, model, provider, combo_name, combo_step_id, "
        "status, error_type, duration, tokens_in, tokens_out "
        "FROM call_logs "
        "WHERE timestamp >= ? AND timestamp < ? "
        "AND model != 'connection-test' "
        "ORDER BY timestamp"
    )

    try:
        conn = sqlite3.connect(uri, uri=True)
        try:
            rows = conn.execute(query, (since_str, until_str)).fetchall()
        finally:
            conn.close()
    except sqlite3.Error as exc:
        raise GatewayLogError("Falha ao ler os registros do OmniRoute") from exc

    result: list[GatewayCall] = []

    combo_step_re = re.compile(r"-model-(\d+)-")
    for (
        call_id,
        ts_str,
        model,
        provider,
        combo_name,
        combo_step_id,
        status,
        error_type,
        duration,
        tokens_in,
        tokens_out,
    ) in rows:
        # Converter timestamp
        ts = datetime.fromisoformat(ts_str.replace("Z", "+00:00"))

        # Determinar combo_step
        combo_step: int | None = None
        if combo_step_id is not None:
            match = combo_step_re.search(combo_step_id)
            if match:
                combo_step = int(match.group(1))

        # Tokens e duração
        tokens_in = tokens_in if tokens_in is not None else 0
        tokens_out = tokens_out if tokens_out is not None else 0

        call = GatewayCall(
            call_id=call_id,
            timestamp=ts,
            model=model,
            provider=provider,
            combo_name=combo_name,
            combo_step=combo_step,
            status=status,
            error_type=error_type,
            duration_ms=duration,
            tokens_in=tokens_in,
            tokens_out=tokens_out,
        )
        result.append(call)

    return result
