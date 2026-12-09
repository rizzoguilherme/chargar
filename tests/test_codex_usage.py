"""Rollouts fictícios: identidade, contadores por resposta e falhas fechadas."""

import copy
import json
import tempfile
import unittest
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

from central_ia import codex_usage

SESSION = "00000000-0000-4000-8000-000000000001"
OTHER = "00000000-0000-4000-8000-000000000002"
START = datetime(2026, 1, 1, 10, tzinfo=UTC)
END = START + timedelta(hours=1)


def records(cwd):
    return [
        {"type": "session_meta", "payload": {"id": SESSION, "cwd": str(cwd)}},
        {
            "type": "turn_context",
            "payload": {"turn_id": "turn-test", "model": "gpt-ficticio", "cwd": str(cwd)},
        },
        response(),
    ]


def response(response_id="resp-test", timestamp="2026-01-01T10:00:00+00:00", **usage):
    counters = dict(
        input_tokens=100,
        cached_input_tokens=60,
        cache_write_input_tokens=0,
        output_tokens=20,
        reasoning_output_tokens=8,
        total_tokens=120,
    )
    counters.update(usage)
    return {
        "timestamp": timestamp,
        "type": "token_usage_record",
        "payload": {
            "thread_id": SESSION,
            "session_id": SESSION,
            "turn_id": "turn-test",
            "response_id": response_id,
            "usage": counters,
            "thread_token_usage": {"total_tokens": 999999},
            "turn_token_usage": {"total_tokens": 999999},
        },
    }


class CodexUsageTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.cwd = Path(directory.name)
        self.path = self.cwd / "rollout.jsonl"
        self.rows = records(self.cwd)

    def write(self, rows=None, suffix=""):
        self.path.write_text(
            "\n".join(json.dumps(row) for row in (self.rows if rows is None else rows)) + suffix,
            encoding="utf-8",
        )

    def read(self, **kwargs):
        self.write()
        return codex_usage.read_codex_turns(
            self.path, START, END, session_id=SESSION, cwd=self.cwd, **kwargs
        )

    def test_normaliza_cache_sem_somar_reasoning_ou_acumulados(self):
        self.rows.append(
            {
                "type": "event_msg",
                "payload": {
                    "type": "token_count",
                    "info": {"total_token_usage": {"total_tokens": 999999}},
                },
            }
        )
        (turn,) = self.read()
        self.assertEqual(
            (
                turn.input_tokens,
                turn.cache_read_tokens,
                turn.cache_write_tokens,
                turn.output_tokens,
            ),
            (40, 60, 0, 20),
        )
        self.assertEqual(turn.total_tokens, 120)
        self.assertEqual(turn.message_id, f"codex:{SESSION}:resp-test")
        self.assertEqual(turn.model, "gpt-ficticio")

    def test_deduplica_e_rejeita_conflito_inclusive_reasoning(self):
        self.rows.append(copy.deepcopy(self.rows[-1]))
        self.assertEqual(len(self.read()), 1)
        for field, value in (("input_tokens", 99), ("reasoning_output_tokens", 7)):
            with self.subTest(field=field):
                self.rows[-1] = response(**{field: value})
                with self.assertRaises(ValueError):
                    self.read()

    def test_limites_semiabertos_e_fuso(self):
        self.rows[2:] = [
            response("before", (START - timedelta(microseconds=1)).isoformat()),
            response(),
            response("end", END.isoformat()),
        ]
        self.assertEqual(len(self.read()), 1)
        self.write()
        offset = timezone(timedelta(hours=-3))
        turns = codex_usage.read_codex_turns(
            self.path,
            START.astimezone(offset),
            END.astimezone(offset),
            session_id=SESSION,
            cwd=self.cwd,
        )
        self.assertEqual(len(turns), 1)
        for since, until in ((END, START), (START, START), (START.replace(tzinfo=None), END)):
            with self.assertRaises(ValueError):
                codex_usage.read_codex_turns(
                    self.path, since, until, session_id=SESSION, cwd=self.cwd
                )

    def test_rejeita_contadores_invalidos_ou_ausentes(self):
        for key in response()["payload"]["usage"]:
            for bad in (None, True, -1, 1.5, "3", 2**63):
                with self.subTest(key=key, bad=bad):
                    self.rows[-1] = response(**{key: bad})
                    with self.assertRaises(ValueError):
                        self.read()
            self.rows[-1] = response()
            del self.rows[-1]["payload"]["usage"][key]
            with self.assertRaises(ValueError):
                self.read()
        for override in (
            dict(cached_input_tokens=101),
            dict(reasoning_output_tokens=21),
            dict(total_tokens=121),
            dict(cache_write_input_tokens=1),
        ):
            self.rows[-1] = response(**override)
            with self.assertRaises(ValueError):
                self.read()

    def test_identidade_e_modelo(self):
        for index, key, value in (
            (0, "id", OTHER),
            (0, "cwd", str(self.cwd / "wrong")),
            (1, "model", ""),
            (1, "model", None),
            (1, "cwd", str(self.cwd / "wrong")),
            (2, "thread_id", OTHER),
            (2, "session_id", OTHER),
            (2, "response_id", ""),
            (2, "turn_id", "missing"),
            (2, "model", "outro-modelo"),
        ):
            with self.subTest(index=index, key=key):
                self.rows = records(self.cwd)
                self.rows[index]["payload"][key] = value
                with self.assertRaises(ValueError):
                    self.read()

    def test_metadados_antes_de_uso_e_ausencia_de_contadores(self):
        for rows in ([], self.rows[:2], self.rows[1:], [self.rows[2], *self.rows[:2]]):
            self.rows = rows
            with self.assertRaises(ValueError):
                self.read()

    def test_json_parcial_nao_e_ignorado_e_nao_vaza_conteudo(self):
        self.write(suffix='\n{"private-example":')
        with self.assertRaisesRegex(ValueError, "JSON") as caught:
            codex_usage.read_codex_turns(self.path, START, END, session_id=SESSION, cwd=self.cwd)
        self.assertNotIn("private-example", str(caught.exception))

    def test_vinculo_valida_meta_sem_exigir_respostas(self):
        self.write(self.rows[:1])
        codex_usage.validate_rollout(self.path, session_id=SESSION, cwd=self.cwd)
        with self.assertRaises(ValueError):
            codex_usage.validate_rollout(self.path, session_id="invalid", cwd=self.cwd)
        with self.assertRaises(OSError):
            codex_usage.validate_rollout(self.cwd / "missing", session_id=SESSION, cwd=self.cwd)

    def test_timestamp_invalido_e_usage_ausente(self):
        for timestamp in (None, "invalid", "2026-01-01T10:00:00"):
            self.rows[-1] = response(timestamp=timestamp)
            with self.assertRaises(ValueError):
                self.read()
        for bad in (None, [], {}):
            self.rows[-1] = response()
            self.rows[-1]["payload"]["usage"] = bad
            with self.assertRaises(ValueError):
                self.read()

    def test_limite_inteiro_e_contextos_de_modelos_distintos(self):
        maximum = 2**63 - 1
        self.rows[-1] = response(input_tokens=maximum - 20, total_tokens=maximum)
        self.assertEqual(self.read()[0].total_tokens, maximum)
        self.rows.append(
            {
                "type": "turn_context",
                "payload": {
                    "turn_id": "second-turn",
                    "model": "outro-ficticio",
                    "cwd": str(self.cwd),
                },
            }
        )
        second = response("second-response")
        second["payload"]["turn_id"] = "second-turn"
        self.rows.append(second)
        self.assertEqual([turn.model for turn in self.read()], ["gpt-ficticio", "outro-ficticio"])

    def test_resposta_antes_do_contexto_do_mesmo_turno(self) -> None:
        """Aceita resposta cujo contexto explicito aparece depois no rollout."""
        self.rows = [self.rows[0], self.rows[2], self.rows[1]]
        (turn,) = self.read()
        self.assertEqual(turn.model, "gpt-ficticio")
        self.assertEqual(turn.total_tokens, 120)

    def test_contexto_posterior_conflitante_continua_rejeitado(self) -> None:
        """Rejeita modelos conflitantes mesmo com contextos posteriores."""
        self.rows = [self.rows[0], self.rows[2], self.rows[1]]
        conflicting = copy.deepcopy(self.rows[-1])
        conflicting["payload"]["model"] = "outro-ficticio"
        self.rows.append(conflicting)
        with self.assertRaisesRegex(ValueError, "Modelo do turno Codex conflitante"):
            self.read()


if __name__ == "__main__":
    unittest.main()
