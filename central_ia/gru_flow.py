"""Piloto opcional LangGraph para dados sintéticos; não emite GRU nem acessa navegador."""

from __future__ import annotations

import re
from datetime import date
from decimal import Decimal
from collections.abc import Callable
from typing import TypedDict

try:
    from langgraph.checkpoint.memory import InMemorySaver
    from langgraph.graph import END, START, StateGraph
    from langgraph.graph.state import CompiledStateGraph
    from langgraph.types import interrupt
except ModuleNotFoundError:  # LangGraph é opcional para o fluxo HTTP da GRU.
    InMemorySaver = None
    END = START = StateGraph = None
    CompiledStateGraph = object
    interrupt = None

from central_ia.gru_dates import calculate_dates
from central_ia.gru_message import parse_gru_message


class GruState(TypedDict, total=False):
    """Estado de um lote pequeno durante a sessão de conferência."""

    requests: list[dict[str, str]]
    message: str
    prepared: list[dict[str, str]]
    approved: bool | None
    status: str


def _cnpj_checksum_ok(digits: str) -> bool:
    if len(set(digits)) == 1:
        return False
    for size in (12, 13):
        weights = ([6] if size == 13 else []) + [5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2]
        total = sum(int(d) * w for d, w in zip(digits[:size], weights, strict=False))
        if int(digits[size]) != (11 - total % 11) % 11 % 10:
            return False
    return True


def _prepare(state: GruState) -> GruState:
    requests = state.get("requests")
    if not isinstance(requests, list) or not 1 <= len(requests) <= 10:
        raise ValueError("Lote deve conter de uma a dez solicitações")
    prepared = []
    for request in requests:
        if (
            not isinstance(request, dict)
            or set(request) != {"company", "cnpj", "principal", "message_date"}
            or any(not isinstance(value, str) or len(value) > 256 for value in request.values())
        ):
            raise ValueError("Solicitação fora do contrato")
        if not request["company"].strip():
            raise ValueError("Nome do contribuinte obrigatório")
        cnpj = request["cnpj"]
        if not re.fullmatch(r"(?:[0-9]{14}|[0-9]{2}\.[0-9]{3}\.[0-9]{3}/[0-9]{4}-[0-9]{2})", cnpj):
            raise ValueError("Formato de CNPJ inválido")
        if not _cnpj_checksum_ok(re.sub(r"[^0-9]", "", cnpj)):
            raise ValueError("CNPJ inválido: dígitos verificadores não conferem")
        principal = request["principal"]
        if not re.fullmatch(
            r"(?:0|[1-9][0-9]*|[1-9][0-9]{0,2}(?:\.[0-9]{3})+),[0-9]{2}", principal
        ):
            raise ValueError("Valor principal deve usar formato brasileiro com centavos")
        amount = Decimal(principal.replace(".", "").replace(",", "."))
        if amount <= 0:
            raise ValueError("Valor principal deve ser positivo")
        try:
            message_date = date.fromisoformat(request["message_date"])
        except ValueError:
            raise ValueError("Data da mensagem inválida; use AAAA-MM-DD") from None
        dates = calculate_dates(message_date)
        prepared.append(
            {
                "company": request["company"].strip(),
                "cnpj": re.sub(r"[^0-9]", "", cnpj),
                "principal": format(amount, ".2f"),
                "message_date": message_date.isoformat(),
                "competence": dates.competence,
                "due_date": dates.due_date.strftime("%d/%m/%Y"),
                "ug": "160777",
                "service": "033325",
            }
        )
    return {"prepared": prepared, "approved": None, "status": "awaiting_review"}


def prepare_requests(requests: list[dict[str, str]]) -> list[dict[str, str]]:
    """Valida e normaliza um lote de solicitações para o formulário da GRU."""
    result = _prepare({"requests": requests})
    return result["prepared"]


def _review(state: GruState) -> GruState:
    approved = interrupt({"action": "review_only", "prepared": state["prepared"]})
    if type(approved) is not bool:
        raise ValueError("Conferência deve responder verdadeiro ou falso")
    return {"approved": approved, "status": "reviewed" if approved else "rejected"}


def _extract(state: GruState) -> GruState:
    return {"requests": parse_gru_message(state.get("message", ""))}


def build_gru_flow(
    *,
    from_message: bool = False,
    fill: Callable[[list[dict[str, str]]], None] | None = None,
) -> CompiledStateGraph:
    """Cria extrair (opcional) → preparar → conferir → preencher (opcional), sem emissão.

    `fill` só roda depois da aprovação e recebe os itens preparados; não paga nem emite.
    """
    if StateGraph is None or InMemorySaver is None or interrupt is None:
        raise RuntimeError("LangGraph não está instalado neste ambiente")
    graph = StateGraph(GruState)
    graph.add_node("prepare", _prepare)
    graph.add_node("review", _review)
    if from_message:
        graph.add_node("extract", _extract)
        graph.add_edge(START, "extract")
        graph.add_edge("extract", "prepare")
    else:
        graph.add_edge(START, "prepare")
    graph.add_edge("prepare", "review")
    if fill is None:
        graph.add_edge("review", END)
    else:

        def _fill(state: GruState) -> GruState:
            fill(state["prepared"])
            return {"status": "filled"}

        graph.add_node("fill", _fill)
        graph.add_conditional_edges("review", lambda s: "fill" if s["approved"] else END)
        graph.add_edge("fill", END)
    return graph.compile(checkpointer=InMemorySaver())
