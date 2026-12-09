"""Google Tarefas do dono: listar direto; criar e concluir só pelo cartão (lista padrão)."""

from __future__ import annotations

import json
from datetime import date
from typing import Any

from central_ia.google_common import (
    SCOPE_TASKS,
    GoogleClient,
    google_id,
    load_credentials,
    only_keys,
    text_arg,
)
from central_ia.mcp_http_server import Tool

_HOST = "www.googleapis.com"
_LIST = "/tasks/v1/lists/@default/tasks"


class TasksTools:
    """Só a lista padrão do dono; sem apagar nem editar tarefas."""

    def __init__(self, client: GoogleClient) -> None:
        """Cliente já autorizado com o escopo tasks."""
        self._client = client

    def tools(self) -> dict[str, Tool]:
        """Listar direto; criar e concluir passam pelo cartão."""
        return {
            "tarefas_listar": Tool(
                "tarefas_listar",
                "Lista tarefas abertas do Google Tarefas do dono (lista padrão). Conteúdo privado.",
                {"type": "object", "additionalProperties": False, "properties": {}},
                self.list,
            ),
            "tarefas_criar": Tool(
                "tarefas_criar",
                "Cria tarefa na lista padrão do Google Tarefas, após aprovação no cartão. "
                "vencimento opcional YYYY-MM-DD.",
                {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["titulo"],
                    "properties": {
                        "titulo": {"type": "string", "maxLength": 200},
                        "notas": {"type": "string", "maxLength": 1000},
                        "vencimento": {"type": "string", "maxLength": 10},
                    },
                },
                self.create,
            ),
            "tarefas_concluir": Tool(
                "tarefas_concluir",
                "Marca tarefa como concluída pelo id, após aprovação no cartão.",
                {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["tarefa_id"],
                    "properties": {"tarefa_id": {"type": "string", "maxLength": 128}},
                },
                self.complete,
            ),
        }

    def list(self, arguments: dict[str, Any]) -> str:
        """Até 50 tarefas abertas."""
        only_keys(arguments, set())
        data = self._client.call("GET", _HOST, f"{_LIST}?showCompleted=false&maxResults=50")
        rows = [
            {
                "id": item.get("id", ""),
                "titulo": str(item.get("title", ""))[:200],
                "vencimento": str(item.get("due", ""))[:10],
                "notas": str(item.get("notes", ""))[:500],
            }
            for item in data.get("items", [])
        ]
        return json.dumps(rows, ensure_ascii=False)

    def create(self, arguments: dict[str, Any]) -> str:
        """Tarefa nova; valida antes da rede."""
        arguments = only_keys(arguments, {"titulo", "notas", "vencimento"})
        task: dict[str, str] = {"title": text_arg(arguments, "titulo", 200, required=True)}
        if notes := text_arg(arguments, "notas", 1000):
            task["notes"] = notes
        if "vencimento" in arguments:
            try:
                due = date.fromisoformat(str(arguments["vencimento"]))
            except ValueError:
                raise ValueError("vencimento deve ser YYYY-MM-DD") from None
            if len(arguments["vencimento"]) != 10:
                raise ValueError("vencimento deve ser YYYY-MM-DD")
            task["due"] = f"{due.isoformat()}T00:00:00.000Z"
        made = self._client.call("POST", _HOST, _LIST, task, write=True)
        return f"tarefa criada no Google Tarefas: {made.get('id', '?')}"

    def complete(self, arguments: dict[str, Any]) -> str:
        """Só muda o status para concluída."""
        task_id = google_id(only_keys(arguments, {"tarefa_id"}), "tarefa_id")
        self._client.call("PATCH", _HOST, f"{_LIST}/{task_id}", {"status": "completed"}, write=True)
        return f"tarefa concluída: {task_id}"


def load_tasks_tools(token_file: str) -> dict[str, Tool]:
    """Sem escopo tasks no token, nada é anunciado (não derruba o MCP)."""
    credentials = load_credentials(token_file, SCOPE_TASKS)
    return TasksTools(GoogleClient(credentials)).tools() if credentials else {}
