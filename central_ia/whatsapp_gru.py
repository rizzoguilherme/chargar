"""Orquestra a conferência humana de boletos GRU dentro do WhatsApp."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Sequence

from central_ia.gru_flow import prepare_requests
from central_ia.gru_message import missing_gru_fields, parse_gru_message


@dataclass(frozen=True)
class _PendingReview:
    """Lote pronto aguardando a decisão do operador."""

    requester: str
    documents: tuple[Path, ...]


class GruWhatsAppService:
    """Coordena entrada, geração, conferência e envio de PDFs da GRU."""

    def __init__(
        self,
        *,
        review_recipient: str,
        generate_pdfs: Callable[[list[dict[str, str]]], Sequence[Path]],
        send_text: Callable[[str, str], None],
        send_document: Callable[[str, Path], None],
    ) -> None:
        """Cria o serviço com callbacks para o navegador e a Cloud API."""
        self._review_recipient = review_recipient
        self._generate_pdfs = generate_pdfs
        self._send_text = send_text
        self._send_document = send_document
        self._pending: _PendingReview | None = None

    def handle_message(self, sender: str, body: str) -> None:
        """Processa uma mensagem recebida sem aceitar confirmação de terceiros."""
        if sender == self._review_recipient and body.strip().upper() in {"CONFIRMO", "REPROVAR"}:
            self._handle_review_command(body)
            return
        if self._pending is not None:
            self._send_text(sender, "Há uma conferência pendente; aguarde a decisão do operador.")
            return
        try:
            requests = parse_gru_message(body)
        except ValueError:
            self._request_missing_fields(sender, body)
            return
        try:
            prepared = prepare_requests(requests)
        except ValueError as error:
            self._send_text(sender, f"Dados inválidos: {error}")
            return
        try:
            documents = tuple(self._generate_pdfs(prepared))
        except (OSError, RuntimeError, TimeoutError, ValueError):
            self._send_text(sender, "Não foi possível preparar o PDF da GRU. Tente novamente.")
            return
        if len(documents) != len(prepared) or any(not isinstance(path, Path) for path in documents):
            raise ValueError("Gerador de PDF retornou quantidade inválida")
        self._pending = _PendingReview(sender, documents)
        self._send_text(
            self._review_recipient,
            f"Lote com {len(documents)} PDF(s) pronto para conferência. "
            "Responda CONFIRMO ou REPROVAR.",
        )
        for document in documents:
            self._send_document(self._review_recipient, document)

    def _request_missing_fields(self, sender: str, body: str) -> None:
        try:
            missing = missing_gru_fields(body)
        except ValueError:
            self._send_text(sender, "Não consegui identificar uma solicitação de GRU válida.")
            return
        if missing:
            self._send_text(sender, "Faltam os campos obrigatórios: " + ", ".join(missing) + ".")
            return
        self._send_text(sender, "Revise o formato da mensagem e tente novamente.")

    def _handle_review_command(self, body: str) -> None:
        command = body.strip().upper()
        if command not in {"CONFIRMO", "REPROVAR"}:
            self._send_text(self._review_recipient, "Responda CONFIRMO ou REPROVAR.")
            return
        if self._pending is None:
            self._send_text(self._review_recipient, "Não há lote aguardando conferência.")
            return
        pending = self._pending
        self._pending = None
        if command == "REPROVAR":
            self._send_text(pending.requester, "O lote foi reprovado na conferência.")
            self._send_text(
                self._review_recipient, "Lote reprovado; nada foi enviado ao solicitante."
            )
            return
        for document in pending.documents:
            self._send_document(pending.requester, document)
        self._send_text(pending.requester, "PDF da GRU enviado.")
        self._send_text(self._review_recipient, "Lote confirmado e enviado ao solicitante.")
