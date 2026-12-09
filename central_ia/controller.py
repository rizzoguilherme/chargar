"""Máquina de estados síncrona com revisão independente e checkpoint transportável."""

import hashlib
import json
import time
from collections.abc import Callable

from central_ia.adapters import Agent, AgentReply
from central_ia.local_agent import SensitiveContentError, ensure_safe
from central_ia.protocol import ProtocolError, Task, make_message
from central_ia.store import StateConflict, Store
from central_ia.usage import KINDS, UsageLog
from central_ia.workspace import Workspace, WorkspaceError


class _Stop(Exception):
    pass


def _unique(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result = {}
    for key, value in pairs:
        if key in result:
            raise ProtocolError("Campo duplicado")
        result[key] = value
    return result


class Controller:
    """Valida propostas, limita chamadas e mantém um coordenador por tarefa."""

    def __init__(
        self,
        store: Store,
        workspace: Workspace,
        agents: dict[str, Agent],
        verifier: Callable[[], bool],
        *,
        rules: str = "",
        manifest: dict[str, object] | None = None,
        usage: UsageLog | None = None,
        kind: str = "outro",
    ) -> None:
        """Recebe verificações e regras escolhidas pelo operador, nunca pelo modelo.

        `usage` (opcional) registra cada chamada de agente; `kind` rotula o tipo da tarefa.
        """
        if kind not in KINDS:
            raise ValueError("Tipo de tarefa inválido")
        self.usage, self.kind = usage, kind
        self.store, self.workspace, self.agents, self.verifier = store, workspace, agents, verifier
        self.rules, self.manifest = rules, manifest or {}
        self.context: dict[str, object] = {}
        self.task: Task | None = None

    def _record_usage(self, name: str, prompt: str, reply: AgentReply, duration: float) -> None:
        """Registra a chamada; qualquer falha do registro é ignorada e nunca altera a tarefa."""
        if self.usage is None:
            return
        try:
            self.usage.record_call(
                agent=name,
                model=reply.model,
                kind=self.kind,
                duration_s=duration,
                status=reply.status,
                error_code=reply.error_code,
                prompt_bytes=len(prompt.encode("utf-8")),
                response_bytes=len((reply.content or "").encode("utf-8")),
            )
        except Exception:
            return

    def _save(self) -> None:
        self.store.save_context(self.task.task_id, self.context)

    def _state(self) -> str:
        return self.store.checkpoint(self.task.task_id)["state"]

    def _transition(self, state: str) -> None:
        self.store.transition(self.task.task_id, self._state(), state)

    def _stop(self, state: str, reason: str) -> None:
        self.context["reason"] = reason
        self.context["resume_stage"] = self._state()
        self._save()
        self._transition(state)
        raise _Stop

    def _checkpoint(self) -> dict[str, object]:
        return {
            "state": self._state(),
            "decisions": self.context["decisions"][-20:],
            "files": self.workspace.snapshot(),
            "checks": self.context["checks"][-20:],
            "pending": self._state(),
        }

    def _ask(self, name: str, kind: str) -> dict[str, object] | None:
        """None representa indisponibilidade reconhecida; demais falhas interrompem."""
        for retry in range(2):
            if self.store.checkpoint(self.task.task_id)["calls"] >= 10:
                self._stop("failed", "call_limit")
            ensure_safe(self.task.objective)
            ensure_safe(self.rules)
            source = self.workspace.snapshot()
            if self.context.get("hashes") and source != self.context["hashes"]:
                self._stop("needs_attention", "workspace_changed")
            files = self.workspace.contents()
            ensure_safe(json.dumps(files, ensure_ascii=False))
            if self.workspace.snapshot() != source:
                self._stop("needs_attention", "workspace_changed")
            history = self.store.application_history(self.task.task_id)
            previous = history[-1]["before"] if history else {}
            messages = self.store.checkpoint(self.task.task_id)["messages"]
            summaries = [
                {
                    key: message[key]
                    for key in ("message_id", "correlation_id", "sender", "recipient", "kind")
                }
                for message in messages
            ]
            findings = next(
                (
                    message["payload"]["findings"]
                    for message in reversed(messages)
                    if message["kind"] == "review"
                ),
                [],
            )
            checkpoint = self._checkpoint()
            request_kind = "task" if self._state() == "planning" else "checkpoint"
            request_payload = (
                {"objective": self.task.objective, "allowed_files": list(self.task.allowed_files)}
                if request_kind == "task"
                else checkpoint
            )
            request = make_message(self.task, "controller", name, request_kind, request_payload)
            prompt = json.dumps(
                {
                    "objective": self.task.objective,
                    "allowed_files": list(self.task.allowed_files),
                    "checkpoint": checkpoint,
                    "files": files,
                    "previous_files": previous,
                    "messages": summaries,
                    "review_findings": findings,
                    "rules": self.rules,
                    "expected_payload": kind,
                    "contract": {
                        "task": {
                            "objective": self.task.objective,
                            "allowed_files": list(self.task.allowed_files),
                        },
                        "result": {
                            "files": {"transform.py": "conteúdo UTF-8 dos arquivos autorizados"}
                        },
                        "review": {"approved": True, "findings": []},
                    }[kind],
                    "instruction": "Retorne somente o objeto payload JSON do contrato. Sem ferramentas ou comandos."
                    + (
                        " Nesta etapa não implemente: apenas confirme o plano repetindo o contrato."
                        if kind == "task"
                        else ' A chave de topo deve ser exatamente "files", cujo valor mapeia '
                        "cada arquivo autorizado ao código completo."
                        if kind == "result"
                        else ""
                    ),
                    "format_retry": bool(retry),
                },
                ensure_ascii=False,
            )
            ensure_safe(prompt)
            if len(prompt.encode("utf-8")) > 262144:
                self._stop("needs_attention", "context_limit")
            if kind == "result":
                self.context["source"] = source
                self._save()
            self.store.append(request)
            attempt = self.store.start_attempt(self.task.task_id, name, self._state())
            started = time.monotonic()
            reply = self.agents[name].invoke(prompt, 300.0)
            self._record_usage(name, prompt, reply, time.monotonic() - started)
            if reply.terminated is not True:
                self._stop("needs_attention", "process_unconfirmed")
            statuses = {"available", "limited", "unavailable", "unknown", "permission_denied"}
            status = reply.status if reply.status in statuses else "unknown"
            self.store.finish_attempt(attempt, status)
            if self.workspace.snapshot() != source:
                self._stop("needs_attention", "workspace_changed")
            if status in {"limited", "unavailable"}:
                self.store.append(
                    make_message(
                        self.task,
                        name,
                        "controller",
                        "availability",
                        {"status": status, "error_code": "agent_unavailable"},
                        request.message_id,
                    )
                )
                return None
            if status != "available":
                self._stop(
                    "needs_attention",
                    "permission_denied" if status == "permission_denied" else "agent_unknown",
                )
            try:
                if not isinstance(reply.content, str) or len(reply.content.encode("utf-8")) > 65536:
                    raise ProtocolError("Resposta inválida")
                ensure_safe(reply.content)
                payload = json.loads(reply.content, object_pairs_hook=_unique)
                ensure_safe(json.dumps(payload, ensure_ascii=False))
                message = make_message(
                    self.task, name, "controller", kind, payload, request.message_id
                )
                self.store.append(message)
                return message.payload
            except SensitiveContentError:
                self._stop("needs_attention", "sensitive_content")
            except (ProtocolError, ValueError, TypeError, RecursionError):
                if retry:
                    self._stop("needs_attention", "invalid_message")
        raise AssertionError("Etapa sem resultado")

    def _coordinate(self) -> None:
        order = ["codex", "claude", "gemini"]
        current = self.context.get("coordinator")
        candidates = ([current] if current else []) + [name for name in order if name != current]
        for name in candidates:
            if name not in self.agents or name in self.context["unavailable"]:
                continue
            self.context["coordinator"] = name
            self._save()
            if self._ask(name, "task") is not None:
                self.context["decisions"].append("Coordenador ativo: " + name)
                self._save()
                return
            self.context["unavailable"].append(name)
            self._save()
        self._stop("waiting_for_agent", "no_coordinator")

    def _correct(self, reason: str) -> None:
        if self.context["corrections"] >= 2:
            self._stop("failed", "correction_limit")
        self.context["corrections"] += 1
        self.context["decisions"].append(reason)
        self.context.pop("proposal", None)
        self.context.pop("source", None)
        self.context["authorized"] = False
        self._save()
        self._transition("executing")

    def _execute(self) -> None:
        if not self.context.get("authorized"):
            self._coordinate()
            self.context["authorized"] = True
            self._save()
        if "proposal" not in self.context:
            if "local-coding" not in self.agents:
                self._stop("waiting_for_agent", "no_executor")
            result = self._ask("local-coding", "result")
            if result is None:
                self._stop("waiting_for_agent", "no_executor")
            self.context["proposal"] = result["files"]
            self._save()
        files, source = self.context["proposal"], self.context["source"]
        target = source | {
            name: hashlib.sha256(code.encode("utf-8")).hexdigest() for name, code in files.items()
        }
        # Após crash, hashes de destino confirmam que a proposta já foi aplicada.
        if self.workspace.snapshot() != target:
            self.workspace.apply(files, source, store=self.store, task_id=self.task.task_id)
        self.context["hashes"] = target
        self._save()
        self._transition("verifying")

    def _review(self) -> None:
        if self.workspace.snapshot() != self.context["hashes"]:
            self._stop("needs_attention", "workspace_changed")
        for name in ("claude", "gemini", "codex"):
            if (
                name not in self.agents
                or name == self.context["coordinator"]
                or name in self.context["unavailable"]
            ):
                continue
            result = self._ask(name, "review")
            if result is None:
                self.context["unavailable"].append(name)
                self._save()
                continue
            self.context["reviewer"] = name
            self._save()
            if self.workspace.snapshot() != self.context["hashes"]:
                self._stop("needs_attention", "workspace_changed")
            if result["approved"]:
                self._transition("completed")
            else:
                # Os findings completos permanecem na mensagem de revisão e no próximo prompt.
                self._correct("Revisão negativa; corrigir findings da mensagem correlacionada")
            return
        self._stop("waiting_for_agent", "no_independent_reviewer")

    def run(self, task: Task) -> str:
        """Retoma somente fronteiras reconciliadas, mantendo exclusão de escritor."""
        self.task = task
        if (
            self.store.load(task.task_id) != task
            or task.allowed_files != self.workspace.allowed_files
        ):
            raise StateConflict("Definição divergente")
        try:
            with self.workspace.execution_lock():
                return self._run_locked()
        except WorkspaceError:
            # Não alterar o estado de outro controlador que ainda mantém o lock.
            return "needs_attention"

    def _run_locked(self) -> str:
        checkpoint = self.store.checkpoint(self.task.task_id)
        self.context = checkpoint["context"] or {"corrections": 0, "decisions": [], "checks": []}
        self.context["unavailable"] = []
        self.context["manifest"] = self.manifest
        if checkpoint["state"] in {"completed", "failed", "needs_attention"}:
            return checkpoint["state"]
        try:
            if self.store.unfinished(self.task.task_id):
                self._stop("needs_attention", "process_unconfirmed")
            self.workspace.recover(self.store, self.task.task_id)
            expected = self.context.get("hashes")
            if self._state() == "executing" and "proposal" in self.context:
                target = self.context["source"] | {
                    name: hashlib.sha256(code.encode("utf-8")).hexdigest()
                    for name, code in self.context["proposal"].items()
                }
                if self.workspace.snapshot() == target:
                    expected = target
            if expected and self.workspace.snapshot() != expected:
                self._stop("needs_attention", "workspace_changed")
            self._save()
            if self._state() == "waiting_for_agent":
                self._transition(self.context["resume_stage"])
            if self._state() == "pending":
                self._transition("planning")
            while True:
                state = self._state()
                if state == "planning":
                    self._coordinate()
                    self._transition("executing")
                elif state == "executing":
                    self._execute()
                elif state == "verifying":
                    passed = self.verifier()
                    if type(passed) is not bool:
                        self._stop("needs_attention", "invalid_verifier")
                    if self.workspace.snapshot() != self.context["hashes"]:
                        self._stop("needs_attention", "workspace_changed")
                    self.context["checks"].append(
                        "acceptance_passed" if passed else "acceptance_failed"
                    )
                    self._save()
                    if passed:
                        self._transition("reviewing")
                    else:
                        self._correct("Testes de aceitação falharam")
                elif state == "reviewing":
                    self._review()
                else:
                    return state
        except _Stop:
            return self._state()
        except (
            WorkspaceError,
            ProtocolError,
            SensitiveContentError,
            OSError,
            ValueError,
            KeyError,
            TypeError,
            RecursionError,
        ):
            self.context["reason"] = "validation_or_workspace_error"
            self._save()
            if self._state() not in {"needs_attention", "failed", "completed"}:
                self._transition("needs_attention")
            return self._state()
