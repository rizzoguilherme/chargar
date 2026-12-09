"""Contratos de mensagens e rejeição de entrada não confiável."""

import json
import unittest
from uuid import uuid4

from central_ia.protocol import Envelope, ProtocolError, Task, make_message, parse_message


class ProtocolTests(unittest.TestCase):
    def setUp(self):
        self.task = Task(str(uuid4()), "Normalizar espaços", ("transform.py",))

    def test_todos_payloads_validos(self):
        cases = {
            "task": {"objective": self.task.objective, "allowed_files": ["transform.py"]},
            "result": {"files": {"transform.py": "# sintético\n"}},
            "review": {"approved": True, "findings": []},
            "checkpoint": {
                "state": "executing",
                "decisions": [],
                "files": {},
                "checks": [],
                "pending": "executar",
            },
            "availability": {"status": "unavailable", "error_code": "not_installed"},
        }
        for kind, payload in cases.items():
            with self.subTest(kind=kind):
                msg = make_message(self.task, "codex", "controller", kind, payload)
                self.assertIsInstance(msg, Envelope)
                parsed = parse_message(msg.to_json(), self.task)
                self.assertEqual(parsed.kind, kind)
                self.assertEqual(parsed.payload, payload)

    def test_rejeita_envelope_malformado(self):
        msg = make_message(
            self.task, "local-coding", "controller", "result", {"files": {"transform.py": "pass\n"}}
        )
        original = json.loads(msg.to_json())
        for field, value in [
            ("kind", "execute_shell"),
            ("schema_version", True),
            ("schema_version", 2),
            ("task_id", str(uuid4())),
            ("message_id", "inválido"),
            ("recipient", "shell"),
            ("created_at", "ontem"),
            ("extra", 1),
        ]:
            with self.subTest(field=field, value=value):
                with self.assertRaises(ProtocolError):
                    parse_message(json.dumps(original | {field: value}), self.task)
        for raw in ['{"kind":', "[]", "x" * 65537, '{"kind":1,"kind":2}']:
            with self.subTest(raw=raw[:30]), self.assertRaises(ProtocolError):
                parse_message(raw, self.task)

    def test_rejeita_payload_invalido_sem_expor_conteudo(self):
        for payload in [
            {"files": {"outside.py": "pass"}},
            {"files": {"transform.py": "x" * 32769}},
            {"files": {"transform.py": 1}},
            {"files": {}, "extra": 1},
        ]:
            with self.subTest(payload=str(payload)[:60]), self.assertRaises(ProtocolError):
                make_message(self.task, "local-coding", "controller", "result", payload)
        with self.assertRaises(ProtocolError):
            make_message(
                self.task, "claude", "controller", "review", {"approved": "sim", "findings": []}
            )

    def test_tarefa_recusa_caminhos_externos_e_limites(self):
        for paths in [
            ("../fora.py",),
            ("C:/fora.py",),
            ("//host/share/a",),
            ("a.py",) * 5,
            ("a.py", "a.py"),
            ("a:b",),
            (),
        ]:
            with self.subTest(paths=paths), self.assertRaises(ProtocolError):
                Task(str(uuid4()), "Teste", paths)


if __name__ == "__main__":
    unittest.main()
