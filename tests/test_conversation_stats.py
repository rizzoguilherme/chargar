import json
import unittest

from central_ia.agent_chat import ChatError, Conversation


class _Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


class _Client:
    """Cada `complete_message` gasta o tempo combinado no relógio falso."""

    def __init__(self, clock, steps):
        self.clock = clock
        self.steps = list(steps)

    def complete_message(self, messages, tools=None):
        seconds, message = self.steps.pop(0)
        self.clock.now += seconds
        return message

    def complete(self, messages):
        seconds, message = self.steps.pop(0)
        self.clock.now += seconds
        return message["content"]


class _Tools:
    def __init__(self, clock, seconds):
        self.clock = clock
        self.seconds = seconds

    discovery_seconds = 0.0

    def definitions(self):
        self.clock.now += self.discovery_seconds
        return []

    def run(self, name, raw_arguments):
        self.clock.now += self.seconds
        return "resultado"


def _call():
    return {
        "role": "assistant",
        "content": "",
        "tool_calls": [
            {"id": "c1", "type": "function", "function": {"name": "agora", "arguments": "{}"}}
        ],
    }


def _text(text="Pronto."):
    return {"role": "assistant", "content": text}


class ConversationStatsTests(unittest.TestCase):
    def test_tool_round_splits_model_and_tool_time(self):
        clock = _Clock()
        client = _Client(clock, [(2.0, _call()), (3.0, _text())])
        chat = Conversation(client, tools=_Tools(clock, 0.5), clock=clock)

        self.assertEqual(chat.reply("que horas são?"), "Pronto.")

        self.assertEqual(
            chat.last_stats, {"rounds": 2, "discovery_s": 0.0, "model_s": 5.0, "tools_s": 0.5}
        )

    def test_exhausted_tool_rounds_end_with_a_forced_final_answer(self):
        clock = _Clock()
        steps = [(1.0, _call()) for _ in range(8)] + [(1.0, _text("Achei o vídeo."))]
        client = _Client(clock, steps)
        chat = Conversation(client, tools=_Tools(clock, 0.0), clock=clock)

        self.assertEqual(chat.reply("busque"), "Achei o vídeo.")
        self.assertEqual(chat.last_stats["rounds"], 9)

    def test_plain_answer_is_one_round_without_tools(self):
        clock = _Clock()
        chat = Conversation(_Client(clock, [(1.5, _text("oi"))]), clock=clock)

        chat.reply("oi")

        self.assertEqual(
            chat.last_stats, {"rounds": 1, "discovery_s": 0.0, "model_s": 1.5, "tools_s": 0.0}
        )

    def test_slow_tool_discovery_is_not_counted_as_model_time(self):
        clock = _Clock()
        tools = _Tools(clock, 0.0)
        tools.discovery_seconds = 4.0
        chat = Conversation(_Client(clock, [(2.0, _text())]), tools=tools, clock=clock)

        chat.reply("oi")

        self.assertEqual(chat.last_stats["discovery_s"], 4.0)
        self.assertEqual(chat.last_stats["model_s"], 2.0)

    def test_failed_model_call_still_records_its_time(self):
        clock = _Clock()

        class _Failing(_Client):
            def complete_message(self, messages, tools=None):
                self.clock.now += 6.0
                raise ChatError("falha")

        chat = Conversation(_Failing(clock, []), tools=_Tools(clock, 0.0), clock=clock)

        with self.assertRaises(ChatError):
            chat.reply("oi")

        self.assertEqual(chat.last_stats["rounds"], 1)
        self.assertEqual(chat.last_stats["model_s"], 6.0)

    def test_failed_tool_call_still_records_its_time(self):
        clock = _Clock()

        class _Boom(_Tools):
            def run(self, name, raw_arguments):
                self.clock.now += 3.0
                raise RuntimeError("x")

        chat = Conversation(_Client(clock, [(1.0, _call())]), tools=_Boom(clock, 0), clock=clock)

        with self.assertRaises(RuntimeError):
            chat.reply("oi")

        self.assertEqual(chat.last_stats["tools_s"], 3.0)

    def test_log_line_has_the_four_numbers_and_no_text(self):
        from central_ia.telegram_runtime import _format_stats

        line = _format_stats({"rounds": 2, "discovery_s": 4.0, "model_s": 2.5, "tools_s": 0.5})

        self.assertEqual(line, "rodadas=2 descoberta=4.0 s modelo=2.5 s ferramentas=0.5 s")

    def test_stats_are_json_serializable_and_hold_no_text(self):
        clock = _Clock()
        chat = Conversation(_Client(clock, [(1.0, _text("segredo-do-operador"))]), clock=clock)
        chat.reply("pergunta privada")

        dumped = json.dumps(chat.last_stats)

        self.assertNotIn("segredo", dumped)
        self.assertNotIn("privada", dumped)


if __name__ == "__main__":
    unittest.main()
