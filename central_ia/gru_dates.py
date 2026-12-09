"""Datas da GRU calculadas pela data da mensagem, sem chamadas a modelos ou serviços."""

from dataclasses import dataclass
from datetime import date, timedelta


@dataclass(frozen=True)
class GruDates:
    """Competência no formato do portal e vencimento com ajuste de fim de semana."""

    competence: str
    due_date: date


def calculate_dates(message_date: date) -> GruDates:
    """Usa mês atual até dia 20 e soma dez dias corridos, ajustando sábado/domingo."""
    if type(message_date) is not date:
        raise TypeError("Data da mensagem deve ser uma data sem horário")
    month, year = message_date.month, message_date.year
    if message_date.day >= 21:
        month = month % 12 + 1
        if month == 1:
            year += 1
    due_date = message_date + timedelta(days=10)
    if due_date.weekday() >= 5:
        due_date += timedelta(days=7 - due_date.weekday())
    return GruDates(competence=f"{month:02d}/{year:04d}", due_date=due_date)
