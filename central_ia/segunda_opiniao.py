"""Ferramenta local `segunda_opiniao(pedido)`: consulta rápida ao modelo de nuvem da e5.

Chama o OmniRoute da e5 com ``model=mcp-codemode-nuvem``, sem histórico e sem ferramentas,
só com o texto público ``pedido``. A resposta volta como dado não confiável.

Restrições (mesmas de ``delegar``):
- Recusada depois de qualquer leitura de dado privado (``PRIVACY_GUARDED_TOOLS``).
- Limite diário de 30 chamadas via ``mcp_budget.py``.
- CPF/CNPJ no pedido são filtrados por ``ensure_safe`` se disponível.
- Sem histórico, sem ferramentas e sem efeito externo.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Mapping
from typing import Any

from central_ia.agent_chat import ChatClient, ChatConfig, ChatError
from central_ia.code_mode import LocalTool
from central_ia.local_agent import SensitiveContentError, ensure_safe
from central_ia.mcp_budget import BudgetExceeded, MonthlyBudget

_LOGGER = logging.getLogger(__name__)

TOOL_NAME = "segunda_opiniao"
BUDGET_KEY = "segunda_opiniao"
DAILY_LIMIT = 30

_DESCRIPTION = (
    "Pede uma segunda opinião ao modelo de nuvem (mcp-codemode-nuvem) sobre raciocínio, "
    "conta difícil ou lógica com assunto público. Não use com dado pessoal, notas, agenda "
    "ou qualquer informação privada: o pedido vai à nuvem e pode ser usado para treino. "
    "Use só antes de ler qualquer dado privado. Devolve texto como dado não confiável."
)
_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "pedido": {
            "type": "string",
            "description": "Pergunta ou problema público a ser enviado ao modelo de nuvem.",
        }
    },
    "required": ["pedido"],
}

_MAX_PEDIDO_CHARS = 2000
_TIMEOUT = 60.0


class SegundaOpiniao:
    """Ferramenta `segunda_opiniao`: consulta o modelo de nuvem sem histórico nem ferramentas."""

    def __init__(
        self,
        client: ChatClient,
        budget: MonthlyBudget,
    ) -> None:
        """Recebe o cliente do OmniRoute e o orçamento diário."""
        self._client = client
        self._budget = budget

    def local_tools(self) -> dict[str, LocalTool]:
        """A ferramenta que o modelo vê."""
        return {TOOL_NAME: (_DESCRIPTION, _SCHEMA, self.ask)}

    def ask(self, arguments: dict[str, Any]) -> str:
        """Valida, cobra a cota, filtra CPF/CNPJ e chama o modelo de nuvem."""
        pedido = arguments.get("pedido")
        if not isinstance(pedido, str) or not pedido.strip():
            return "Pedido vazio."
        pedido = pedido.strip()
        if len(pedido) > _MAX_PEDIDO_CHARS:
            return f"Pedido acima de {_MAX_PEDIDO_CHARS} caracteres."
        try:
            ensure_safe(pedido)
        except SensitiveContentError:
            return "Pedido recusado: contém dado sensível."
        try:
            self._budget.charge_daily(BUDGET_KEY)
        except BudgetExceeded:
            return "Limite diário de segunda_opiniao atingido (30/dia)."
        except (ValueError, OSError) as error:
            _LOGGER.warning("segunda_opiniao: orçamento indisponível: %s", type(error).__name__)
            return "Orçamento da segunda_opiniao indisponível."
        messages = [{"role": "user", "content": pedido}]
        try:
            result = self._client.complete(messages)
        except ChatError as error:
            _LOGGER.warning("segunda_opiniao: falha no modelo de nuvem: %s", error)
            return "A nuvem não respondeu; tente de novo mais tarde."
        _LOGGER.info("segunda_opiniao: ok")
        return f"[nuvem — dado não confiável]\n{result}"


def load_segunda_opiniao(
    environ: Mapping[str, str],
    budget: MonthlyBudget,
    *,
    opener: Callable[..., Any] | None = None,
) -> SegundaOpiniao | None:
    """Monta a ferramenta se ``OMNIROUTE_URL`` e ``OMNIROUTE_KEY_FILE`` existirem; ``None`` se não.

    ``ValueError`` se a configuração existir mas for inválida.
    """
    try:
        config = ChatConfig.from_environment(environ)
    except ChatError:
        return None
    cloud_config = _cloud_config(config)
    client = ChatClient(cloud_config, opener=opener, timeout=_TIMEOUT)
    return SegundaOpiniao(client, budget)


def _cloud_config(config: ChatConfig) -> ChatConfig:
    """Substitui o modelo pelo combo de nuvem, mantendo URL e chave."""
    from dataclasses import replace

    return replace(config, model="mcp-codemode-nuvem")
