"""Fluxo completo, limites e passagem por checkpoint comum."""

import json
import unittest
from unittest.mock import patch

from central_ia.adapters import AgentReply
from central_ia.controller import Controller
from tests.fakes import ScriptedAgent, flow_fixture, plan, result, review


class FlowTests(unittest.TestCase):
    def test_maior_finding_valido_permite_correcao(self):
        with flow_fixture() as (task, store, _, agents, controller):
            agents["codex"].replies.append(plan)
            agents["claude"].replies = [
                AgentReply("available", json.dumps({"approved": False, "findings": ["x" * 2048]})),
                review(),
            ]
            self.assertEqual(controller.run(task), "completed")
            self.assertEqual(len(agents["local-coding"].prompts), 2)

    def test_prompt_de_planejamento_pede_confirmacao_sem_implementar(self):
        with flow_fixture() as (task, _, _, agents, controller):
            controller.run(task)
            first = json.loads(agents["codex"].prompts[0])
            self.assertIn("não implemente", first["instruction"])
            executor = json.loads(agents["local-coding"].prompts[0])
            self.assertNotIn("não implemente", executor["instruction"])
            self.assertIn('exatamente "files"', executor["instruction"])

    def test_revisor_recebe_versao_anterior_e_mensagens_relevantes(self):
        with flow_fixture() as (task, store, workspace, agents, controller):
            (workspace.root / "transform.py").write_text("anterior", encoding="utf-8")
            self.assertEqual(controller.run(task), "completed")
            prompt = json.loads(agents["claude"].prompts[0])
            self.assertEqual(prompt["previous_files"], {"transform.py": "anterior"})
            self.assertTrue(any(message["kind"] == "result" for message in prompt["messages"]))

    def test_nao_sobrescreve_edicao_durante_executor(self):
        with flow_fixture() as (task, store, workspace, agents, controller):

            def external_edit(prompt):
                (workspace.root / "transform.py").write_text("externo", encoding="utf-8")
                return result("proposta")

            agents["local-coding"].replies = [external_edit]
            self.assertEqual(controller.run(task), "needs_attention")
            self.assertEqual((workspace.root / "transform.py").read_text(), "externo")

    def test_nao_aprova_edicao_durante_revisao(self):
        with flow_fixture() as (task, store, workspace, agents, controller):

            def external_edit(prompt):
                (workspace.root / "transform.py").write_text("externo", encoding="utf-8")
                return review()

            agents["claude"].replies = [external_edit]
            self.assertEqual(controller.run(task), "needs_attention")
            self.assertNotEqual(store.checkpoint(task.task_id)["state"], "completed")

    def test_unicode_escapado_sensivel_nao_persiste(self):
        encoded = "".join("\\u%04x" % ord(char) for char in "CPF 000.000.000-00")
        content = '{"files":{"transform.py":"' + encoded + '"}}'
        with flow_fixture() as (task, store, workspace, agents, controller):
            agents["local-coding"].replies = [AgentReply("available", content)]
            self.assertEqual(controller.run(task), "needs_attention")
            self.assertNotIn("000.000.000-00", json.dumps(store.checkpoint(task.task_id)))
            self.assertFalse((workspace.root / "transform.py").exists())

    def test_crash_apos_aplicacao_antes_da_transicao(self):
        with flow_fixture() as (task, store, workspace, agents, controller):
            original = store.finish_application

            def interrupt(task_id):
                original(task_id)
                raise KeyboardInterrupt()

            with patch.object(store, "finish_application", side_effect=interrupt):
                with self.assertRaises(KeyboardInterrupt):
                    controller.run(task)
            self.assertEqual(store.checkpoint(task.task_id)["state"], "executing")
            self.assertEqual(
                Controller(store, workspace, agents, lambda: True).run(task), "completed"
            )
            self.assertEqual(len(agents["local-coding"].prompts), 1)

    def test_crash_durante_aplicacao_de_correcao(self):
        with flow_fixture(False) as (task, store, workspace, agents, controller):
            agents["codex"].replies.append(plan)
            agents["claude"].replies = [review(False), review()]
            agents["local-coding"].replies = [result("primeiro"), result("segundo")]
            original = store.finish_application
            count = 0

            def interrupt(task_id):
                nonlocal count
                count += 1
                if count == 2:
                    raise KeyboardInterrupt()
                original(task_id)

            with patch.object(store, "finish_application", side_effect=interrupt):
                with self.assertRaises(KeyboardInterrupt):
                    controller.run(task)
            self.assertEqual(
                Controller(store, workspace, agents, lambda: True).run(task), "completed"
            )
            self.assertEqual(len(agents["local-coding"].prompts), 2)

    def test_limite_de_chamadas_persiste_entre_execucoes(self):
        with flow_fixture() as (task, store, _, agents, controller):
            for _ in range(10):
                attempt = store.start_attempt(task.task_id, "codex", "planning")
                store.finish_attempt(attempt, "unavailable")
            self.assertEqual(controller.run(task), "failed")
            self.assertEqual(agents["codex"].prompts, [])

    def test_fluxo_exige_revisao_positiva_e_correlacao(self):
        with flow_fixture() as (task, store, workspace, agents, controller):
            self.assertEqual(controller.run(task), "completed")
            checkpoint = store.checkpoint(task.task_id)
            self.assertEqual(checkpoint["calls"], 4)
            self.assertTrue((workspace.root / "transform.py").is_file())
            messages = checkpoint["messages"]
            self.assertTrue(all(m["task_id"] == task.task_id for m in messages))
            requests = {m["message_id"] for m in messages if m["sender"] == "controller"}
            self.assertTrue(
                all(
                    m["correlation_id"] in requests for m in messages if m["sender"] != "controller"
                )
            )
            self.assertEqual(len(agents["claude"].prompts), 1)
            self.assertIn("transform.py", agents["claude"].prompts[0])

    def test_revisao_negativa_nunca_completa(self):
        with flow_fixture(False) as (task, store, _, agents, controller):
            agents["codex"].replies.extend([plan, plan])
            self.assertEqual(controller.run(task), "failed")
            self.assertEqual(len(agents["local-coding"].prompts), 3)
            self.assertLessEqual(store.checkpoint(task.task_id)["calls"], 10)

    def test_passagem_apos_planejamento_preserva_checkpoint(self):
        with flow_fixture(codex_replies=[plan, AgentReply("limited", error_code="simulated")]) as (
            task,
            store,
            workspace,
            agents,
            controller,
        ):
            agents["claude"].replies = [plan]
            self.assertEqual(controller.run(task), "waiting_for_agent")
            self.assertEqual(len(agents["local-coding"].prompts), 1)
            prompt = json.loads(agents["claude"].prompts[0])
            self.assertEqual(prompt["checkpoint"]["state"], "executing")
            self.assertEqual(prompt["checkpoint"]["files"], {"transform.py": None})
            self.assertEqual(store.checkpoint(task.task_id)["context"]["coordinator"], "claude")
            agents["gemini"] = ScriptedAgent("gemini", [review()])
            resumed = Controller(store, workspace, agents, lambda: True)
            self.assertEqual(resumed.run(task), "completed")
            self.assertEqual(len(agents["local-coding"].prompts), 1)

    def test_permissao_unknown_e_processo_vivo_nao_geram_fallback(self):
        for reply in [
            AgentReply("permission_denied", error_code="permission_denied"),
            AgentReply("unknown", error_code="timeout"),
            AgentReply("limited", error_code="simulated", terminated=False),
        ]:
            with (
                self.subTest(reply=reply),
                flow_fixture(codex_replies=[reply]) as (task, store, _, agents, controller),
            ):
                self.assertEqual(controller.run(task), "needs_attention")
                self.assertEqual(agents["claude"].prompts, [])
                if not reply.terminated:
                    self.assertEqual(len(store.unfinished(task.task_id)), 1)

    def test_json_invalido_repetido_uma_vez(self):
        bad = AgentReply("available", "não JSON")
        with flow_fixture(codex_replies=[bad, bad]) as (task, store, _, _, controller):
            self.assertEqual(controller.run(task), "needs_attention")
            self.assertEqual(store.checkpoint(task.task_id)["calls"], 2)

    def test_conteudo_sensivel_nao_persiste(self):
        with flow_fixture() as (task, store, _, agents, controller):
            agents["local-coding"].replies = [result("CPF 000.000.000-00")]
            self.assertEqual(controller.run(task), "needs_attention")
            self.assertNotIn("000.000.000-00", json.dumps(store.checkpoint(task.task_id)))

    def test_reinicio_com_tentativa_sem_confirmacao(self):
        with flow_fixture() as (task, store, _, agents, controller):
            store.start_attempt(task.task_id, "codex", "planning")
            self.assertEqual(controller.run(task), "needs_attention")
            self.assertEqual(agents["codex"].prompts, [])

    def test_verificacao_falha_e_duas_correcoes(self):
        with flow_fixture(verifier=lambda: False) as (task, store, _, agents, controller):
            agents["codex"].replies.extend([plan, plan])
            self.assertEqual(controller.run(task), "failed")
            self.assertEqual(agents["claude"].prompts, [])
            self.assertEqual(store.checkpoint(task.task_id)["context"]["corrections"], 2)

    def test_todos_indisponiveis(self):
        with flow_fixture(codex_replies=[AgentReply("unavailable")]) as (
            task,
            _,
            _,
            agents,
            controller,
        ):
            agents["claude"].replies = [AgentReply("unavailable")]
            self.assertEqual(controller.run(task), "waiting_for_agent")
            self.assertEqual(agents["local-coding"].prompts, [])
