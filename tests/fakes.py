"""Agentes roteirizados e workspace real para testes sem rede."""

import json
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from central_ia.adapters import AgentReply
from central_ia.protocol import Task
from central_ia.store import Store
from central_ia.workspace import Workspace


class ScriptedAgent:
    def __init__(self, name, replies):
        self.name, self.replies, self.prompts = name, list(replies), []

    def invoke(self, prompt, timeout):
        self.prompts.append(prompt)
        if not self.replies:
            raise AssertionError("Chamada extra ao agente " + self.name)
        reply = self.replies.pop(0)
        return reply(prompt) if callable(reply) else reply


def plan(prompt):
    data = json.loads(prompt)
    return AgentReply(
        "available",
        json.dumps({"objective": data["objective"], "allowed_files": data["allowed_files"]}),
    )


def result(code="def normalize_spaces(text: str) -> str:\n    return ' '.join(text.split())\n"):
    return AgentReply("available", json.dumps({"files": {"transform.py": code}}))


def review(approved=True):
    return AgentReply(
        "available",
        json.dumps({"approved": approved, "findings": [] if approved else ["Corrigir"]}),
    )


@contextmanager
def flow_fixture(review_approved=True, codex_replies=None, verifier=None):
    from central_ia.controller import Controller

    with TemporaryDirectory() as folder:
        root = Path(folder)
        demo = root / "demo"
        demo.mkdir()
        task = Task(str(uuid4()), "Normalizar espaços", ("transform.py",))
        store = Store(root / "state.sqlite3")
        store.create(task)
        agents = {
            "codex": ScriptedAgent("codex", codex_replies or [plan, plan]),
            "local-coding": ScriptedAgent("local-coding", [result()] * 3),
            "claude": ScriptedAgent("claude", [review(review_approved)] * 3),
        }
        workspace = Workspace(demo, task.allowed_files)
        controller = Controller(store, workspace, agents, verifier or (lambda: True))
        try:
            yield task, store, workspace, agents, controller
        finally:
            store.close()
