"""Contrato comum de respostas sanitizadas dos agentes."""

from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class AgentReply:
    """Resultado normalizado, sem stderr, segredos ou inferência de cota.

    `model` é o modelo que de fato respondeu, quando o executor o informa e o nome é seguro.
    """

    status: str
    content: str | None = None
    session_id: str | None = None
    error_code: str | None = None
    terminated: bool = True
    model: str | None = None


class Agent(Protocol):
    """Participante que recebe contexto fornecido pelo controlador."""

    name: str

    def invoke(self, prompt: str, timeout: float) -> AgentReply:
        """Produz proposta estruturada dentro do tempo máximo."""
        ...
