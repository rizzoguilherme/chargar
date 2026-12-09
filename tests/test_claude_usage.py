"""Leitor dos tokens do coordenador: deduplicação, janela, subagentes e linhas quebradas."""

import json
import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path

from central_ia.claude_usage import CoordinatorTurn, project_dir, read_coordinator_turns


def utc(hour: int, minute: int = 0, second: int = 0) -> datetime:
    return datetime(2026, 10, 20, hour, minute, second, tzinfo=UTC)


def assistant(message_id: str, timestamp: str = "2026-10-20T10:30:00.000Z", **usage) -> dict:
    counters = {
        "input_tokens": 1,
        "cache_creation_input_tokens": 2,
        "cache_read_input_tokens": 3,
        "output_tokens": 4,
    }
    counters.update(usage)
    return {
        "type": "assistant",
        "timestamp": timestamp,
        "message": {
            "id": message_id,
            "model": "claude-ficticio",
            "content": [{"type": "text", "text": "texto ficticio"}],
            "usage": counters,
        },
    }


class ProjectDirTests(unittest.TestCase):
    def test_pasta_do_projeto(self):
        self.assertEqual(
            project_dir(Path("/r"), Path("C:/dev/central-ia")), Path("/r/C--dev-central-ia")
        )


class ReadCoordinatorTurnsTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.project = Path(directory.name) / "C--dev-exemplo"
        self.project.mkdir()

    def write(self, lines, name="sessao.jsonl"):
        path = self.project / name
        path.parent.mkdir(parents=True, exist_ok=True)
        text = "\n".join(line if isinstance(line, str) else json.dumps(line) for line in lines)
        path.write_text(text + "\n", encoding="utf-8")

    def read(self, since=None, until=None):
        return read_coordinator_turns(self.project, since or utc(0), until or utc(23))

    def test_soma_os_quatro_contadores(self):
        self.write(
            [
                assistant(
                    "m1",
                    input_tokens=2,
                    cache_creation_input_tokens=22753,
                    cache_read_input_tokens=52763,
                    output_tokens=579,
                )
            ]
        )
        (turn,) = self.read()
        self.assertEqual(
            (
                turn.input_tokens,
                turn.cache_write_tokens,
                turn.cache_read_tokens,
                turn.output_tokens,
            ),
            (2, 22753, 52763, 579),
        )
        self.assertEqual(turn.total_tokens, 76097)
        self.assertEqual(turn.model, "claude-ficticio")
        self.assertEqual(turn.message_id, "m1")
        self.assertEqual(turn.timestamp, utc(10, 30))

    def test_mesmo_id_conta_uma_vez(self):
        self.write([assistant("m1"), assistant("m1"), assistant("m1")])
        self.assertEqual(len(self.read()), 1)

    def test_mesmo_id_em_arquivos_diferentes_conta_uma_vez(self):
        self.write([assistant("m1")], "a.jsonl")
        self.write([assistant("m1")], "b.jsonl")
        self.assertEqual(len(self.read()), 1)

    def test_ignora_outros_tipos_e_linhas_quebradas(self):
        no_usage = assistant("sem-uso")
        del no_usage["message"]["usage"]
        self.write(
            [
                {"type": "user", "timestamp": "2026-10-20T10:00:00.000Z", "message": {}},
                {"type": "attachment", "timestamp": "2026-10-20T10:00:00.000Z"},
                no_usage,
                "[]",
                "null",
                "",
                assistant("valido"),
                '{"type": "assis',
            ]
        )
        self.assertEqual([turn.message_id for turn in self.read()], ["valido"])

    def test_inclui_subagentes(self):
        self.write([assistant("principal", "2026-10-20T10:00:00.000Z")])
        self.write([assistant("sub", "2026-10-20T10:05:00.000Z")], "sessao/subagents/a.jsonl")
        self.assertEqual([turn.message_id for turn in self.read()], ["principal", "sub"])

    def test_ordena_por_timestamp(self):
        self.write([assistant("tarde", "2026-10-20T12:00:00.000Z")], "a.jsonl")
        self.write([assistant("cedo", "2026-10-20T09:00:00.000Z")], "b.jsonl")
        self.assertEqual([turn.message_id for turn in self.read()], ["cedo", "tarde"])

    def test_janela(self):
        self.write(
            [
                assistant("antes", "2026-10-20T09:59:59.000Z"),
                assistant("dentro", "2026-10-20T10:00:00.000Z"),
                assistant("fim", "2026-10-20T11:00:00.000Z"),
            ]
        )
        turns = self.read(utc(10), utc(11))
        self.assertEqual([turn.message_id for turn in turns], ["dentro"])

    def test_contador_ausente_vira_zero(self):
        line = assistant("m1")
        del line["message"]["usage"]["cache_read_input_tokens"]
        self.write([line])
        (turn,) = self.read()
        self.assertEqual(turn.cache_read_tokens, 0)
        self.assertEqual(turn.total_tokens, 7)

    def test_datetime_ingenuo_recusado(self):
        with self.assertRaises(ValueError):
            read_coordinator_turns(self.project, datetime(2026, 10, 20), utc(23))
        with self.assertRaises(ValueError):
            read_coordinator_turns(self.project, utc(0), datetime(2026, 10, 21))

    def test_pasta_inexistente(self):
        self.assertEqual(read_coordinator_turns(self.project / "nada", utc(0), utc(23)), [])

    def test_nao_guarda_conteudo(self):
        self.write([assistant("m1")])
        (turn,) = self.read()
        self.assertNotIn("texto ficticio", repr(turn))
        self.assertIsInstance(turn, CoordinatorTurn)


if __name__ == "__main__":
    unittest.main()
