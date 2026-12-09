"""Ferramentas locais do Chargar sobre Chamados: `chamado_criar` (escrita) e `chamado_status` (leitura).

`chamado_criar` tem verbo de escrita no nome, então `HybridTools` só o executa depois do cartão do
`write_gate`. O sintoma vira uma linha só antes do cliente (o redator não pega `senha:` seguida de
quebra de linha). Recusa e erro nunca repetem a entrada; o estado vem só dos campos estruturados de
`ChamadoStatus`, nunca do texto da issue ou do PR.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Mapping
from typing import Any

from central_ia.chamado_redacao import RedactionError
from central_ia.chamados import ChamadoClient, ChamadoError, client_from_environment
from central_ia.code_mode import LocalTool

_LOGGER = logging.getLogger(__name__)
_REFORMULE = "Não abri o Chamado: reformule sem números longos, documentos ou valores de senha/chave; descreva o que aconteceu e o que era esperado, começando pelo fato, não pela palavra senha."
_ESTADOS = {
    "aberto": "aberto, aguardando o agente",
    "em_andamento": "em andamento",
    "pronto_para_merge": "pronto para merge, falta você mergear",
    "parou": "parou: estourou o teto de ciclos ou custo, precisa de você",
    "fechado": "fechado",
}
_TEXT = {"type": "string"}


class ChamadoTools:
    """Expõe o `ChamadoClient` ao modelo como duas ferramentas locais."""

    def __init__(self, client: ChamadoClient) -> None:
        """Guarda o cliente (que já tem os tokens; nada daqui os mostra)."""
        self._client = client
        self._evidence: Callable[[], str] | None = None

    def set_evidence(self, evidence: Callable[[], str]) -> None:
        """Fonte da evidência dos últimos turnos (a conversa), anexada pelo código, não pelo modelo."""
        self._evidence = evidence

    def __repr__(self) -> str:
        """Sem tokens."""
        return f"ChamadoTools({self._client!r})"

    def local_tools(self) -> dict[str, LocalTool]:
        """`chamado_criar` (pelo cartão) e `chamado_status` (sem cartão)."""
        return {
            "chamado_criar": (
                "Abre um Chamado (issue no GitHub) para o agente de nuvem corrigir um defeito do "
                "Chargar; passa pelo cartão. Sem nomes, senhas ou dados do operador.",
                {
                    "type": "object",
                    "properties": {
                        "comando": {**_TEXT, "description": "Comando afetado, ex.: /ligar"},
                        "modulo": {**_TEXT, "description": "Módulo do Chargar, ex.: pc_wake"},
                        "sintoma": {**_TEXT, "description": "O que deu errado, numa frase"},
                    },
                    "required": ["comando", "modulo", "sintoma"],
                    "additionalProperties": False,
                },
                self.criar,
            ),
            "chamado_status": (
                "Estado de um Chamado pelo número: ciclo, PR, pronto para merge ou parado. Use "
                "antes de dizer que um defeito foi corrigido.",
                {
                    "type": "object",
                    "properties": {"numero": {"type": "integer", "minimum": 1}},
                    "required": ["numero"],
                    "additionalProperties": False,
                },
                self.status,
            ),
        }

    def criar(self, arguments: dict[str, Any]) -> str:
        """Cria o Chamado; só roda depois do cartão. Resposta curta, sem ecoar a entrada."""
        sintoma = arguments.get("sintoma")
        if isinstance(sintoma, str):
            sintoma = " ".join(sintoma.split())  # toda quebra de linha vira espaço
        evidencia = self._evidence() if self._evidence is not None else ""
        extra = {"evidencia": evidencia} if evidencia else {}
        try:
            numero = self._client.criar(
                arguments.get("comando"), arguments.get("modulo"), sintoma, **extra
            )
        except (RedactionError, ValueError):
            _LOGGER.info("chamado recusado antes da rede")
            return _REFORMULE
        except ChamadoError as error:
            return f"Não consegui abrir o Chamado: {error}"
        return f"Chamado #{numero} aberto."

    def status(self, arguments: dict[str, Any]) -> str:
        """Uma linha com o estado do Chamado, montada só dos campos estruturados."""
        numero = arguments.get("numero")
        if isinstance(numero, str) and numero.strip().isdigit():
            numero = int(numero)
        try:
            found = self._client.status(numero)
        except (ValueError, ChamadoError) as error:
            return f"Não consegui ler o Chamado: {error}"
        line = f"Chamado #{found.numero}: {_ESTADOS.get(found.estado, 'estado desconhecido')}"
        if found.estado == "em_andamento" and found.ciclo:
            line += f", ciclo {found.ciclo}"
        return f"{line} — {found.pr_url}" if found.pr_url else line


def chamado_tools_from_environment(values: Mapping[str, str]) -> ChamadoTools | None:
    """`ChamadoTools` se `client_from_environment` montar o cliente; senão `None`.

    Raises:
        ValueError: repo ou token mal formado (o chamador só desliga o recurso).
    """
    client = client_from_environment(values)
    return ChamadoTools(client) if client is not None else None
