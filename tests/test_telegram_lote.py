"""Lote de texto do Telegram: junta mensagens do mesmo chat dentro da janela (relógio falso)."""

import unittest

from central_ia.telegram_lote import TextBatcher


class FakeClock:
    """Dá ao lote um `timer` que só dispara quando o teste avança o tempo."""

    def __init__(self):
        self.now = 0.0
        self.timers = []

    def timer(self, interval, function):
        clock = self

        class Timer:
            def __init__(self):
                self.due, self.cancelled = clock.now + interval, False

            def start(self):
                clock.timers.append(self)

            def cancel(self):
                self.cancelled = True

            def fire(self):
                function()

        return Timer()

    def advance(self, seconds):
        self.now += seconds
        for timer in sorted(self.timers, key=lambda item: item.due):
            if timer.due <= self.now and not timer.cancelled:
                timer.cancelled = True
                timer.fire()


def _immediate(text):
    return text.startswith("/")


class TextBatcherTest(unittest.TestCase):
    def setUp(self):
        self.clock = FakeClock()
        self.delivered = []
        self.batcher = self._batcher(5)

    def _batcher(self, window, **kwargs):
        return TextBatcher(
            window,
            lambda *args: self.delivered.append(args),
            immediate=_immediate,
            timer=self.clock.timer,
            **kwargs,
        )

    def test_texts_inside_window_become_one_entry_in_order(self):
        self.batcher.submit("1", "oi", 10)
        self.clock.advance(4)
        self.batcher.submit("1", "tudo bem?", 11)
        self.clock.advance(4)  # a segunda mensagem reinicia a janela
        self.assertEqual(self.delivered, [])
        self.clock.advance(1)
        self.assertEqual(self.delivered, [("1", "oi\ntudo bem?", 11)])

    def test_single_text_waits_for_window_then_goes_alone(self):
        self.batcher.submit("1", "oi", 10)
        self.assertEqual(self.delivered, [])
        self.clock.advance(5)
        self.assertEqual(self.delivered, [("1", "oi", 10)])

    def test_zero_window_delivers_at_once(self):
        batcher = self._batcher(0)
        batcher.submit("1", "oi", 10)
        self.assertEqual(self.delivered, [("1", "oi", 10)])

    def test_command_is_immediate_and_flushes_pending_text_first(self):
        self.batcher.submit("1", "oi", 10)
        self.batcher.submit("1", "/zerar", 11)
        self.assertEqual(self.delivered, [("1", "oi", 10), ("1", "/zerar", 11)])
        self.clock.advance(10)
        self.assertEqual(len(self.delivered), 2)  # o relógio velho não reenvia

    def test_media_is_immediate_and_flushes_pending_text_first(self):
        media = {"voice": {}}
        self.batcher.submit("1", "olha", 10)
        self.batcher.submit("1", media, 11)
        self.assertEqual(self.delivered, [("1", "olha", 10), ("1", media, 11)])

    def test_chats_do_not_mix(self):
        self.batcher.submit("1", "a", 1)
        self.batcher.submit("2", "b", 2)
        self.clock.advance(5)
        self.assertCountEqual(self.delivered, [("1", "a", 1), ("2", "b", 2)])

    def test_stale_timer_firing_late_does_not_flush_newer_batch(self):
        self.batcher.submit("1", "a", 1)
        stale = self.clock.timers[0]
        self.clock.advance(3)
        self.batcher.submit("1", "b", 2)
        stale.fire()  # cancel() chegou tarde: o disparo velho não pode antecipar o lote
        self.assertEqual(self.delivered, [])
        self.clock.advance(5)
        self.assertEqual(self.delivered, [("1", "a\nb", 2)])

    def test_delivery_failure_in_timer_is_logged_not_raised(self):
        def broken(*args):
            raise RuntimeError("segredo")

        batcher = TextBatcher(5, broken, immediate=_immediate, timer=self.clock.timer)
        batcher.submit("1", "oi", 1)
        with self.assertLogs("central_ia.telegram_lote", "ERROR") as logs:
            self.clock.advance(5)
        self.assertIn("RuntimeError", logs.output[0])
        self.assertNotIn("segredo", logs.output[0])

    def test_immediate_message_still_delivered_when_batch_flush_fails(self):
        delivered = []

        def deliver(sender, content, message_id):
            if content == "oi":
                raise RuntimeError("falha no lote")
            delivered.append(content)

        batcher = TextBatcher(5, deliver, immediate=_immediate, timer=self.clock.timer)
        batcher.submit("1", "oi", 1)
        with self.assertRaises(RuntimeError):
            batcher.submit("1", "/zerar", 2)
        self.assertEqual(delivered, ["/zerar"])

    def test_oversized_batch_goes_out_at_once(self):
        batcher = self._batcher(5, max_chars=10)
        batcher.submit("1", "123456", 1)
        batcher.submit("1", "789012", 2)
        self.assertEqual(self.delivered, [("1", "123456\n789012", 2)])


class MediaBatchTest(unittest.TestCase):
    """Foto/documento sem legenda junta o texto vizinho como legenda (fase 2)."""

    def setUp(self):
        self.clock = FakeClock()
        self.delivered = []
        self.batcher = TextBatcher(
            5,
            lambda *args: self.delivered.append(args),
            immediate=_immediate,
            timer=self.clock.timer,
        )

    def test_text_after_captionless_photo_becomes_caption(self):
        self.batcher.submit("1", {"photo": [1]}, 1)
        self.batcher.submit("1", "o que é isso?", 2)
        self.assertEqual(self.delivered, [("1", {"photo": [1], "caption": "o que é isso?"}, 2)])

    def test_text_before_captionless_photo_becomes_caption(self):
        self.batcher.submit("1", "olha", 1)
        self.batcher.submit("1", "e resuma", 2)
        self.batcher.submit("1", {"document": {}}, 3)
        self.assertEqual(self.delivered, [("1", {"document": {}, "caption": "olha\ne resuma"}, 3)])

    def test_lone_photo_goes_after_window(self):
        self.batcher.submit("1", {"photo": [1]}, 1)
        self.assertEqual(self.delivered, [])
        self.clock.advance(5)
        self.assertEqual(self.delivered, [("1", {"photo": [1]}, 1)])

    def test_photo_with_caption_and_audio_stay_immediate(self):
        self.batcher.submit("1", "antes", 1)
        self.batcher.submit("1", {"photo": [1], "caption": "já tem"}, 2)
        self.batcher.submit("1", {"voice": {}}, 3)
        self.assertEqual(
            self.delivered,
            [
                ("1", "antes", 1),
                ("1", {"photo": [1], "caption": "já tem"}, 2),
                ("1", {"voice": {}}, 3),
            ],
        )

    def test_second_media_releases_the_held_one(self):
        self.batcher.submit("1", {"photo": [1]}, 1)
        self.batcher.submit("1", {"photo": [2]}, 2)
        self.assertEqual(self.delivered, [("1", {"photo": [1]}, 1)])

    def test_caption_over_telegram_limit_is_not_merged(self):
        self.batcher.submit("1", {"photo": [1]}, 1)
        self.batcher.submit("1", "x" * 1025, 2)
        self.assertEqual(self.delivered[0], ("1", {"photo": [1]}, 1))
        self.clock.advance(5)
        self.assertEqual(self.delivered[1], ("1", "x" * 1025, 2))


if __name__ == "__main__":
    unittest.main()
