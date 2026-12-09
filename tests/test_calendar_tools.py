"""Testes da agenda por iCal (somente leitura), com texto de mentira e relógio fixo."""

import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from central_ia.calendar_tools import CalendarTools, load_calendar_tools

NOW = datetime(2026, 10, 30, 10, 0).astimezone()


def _ical(*events):
    body = "".join(f"BEGIN:VEVENT\r\n{e}\r\nEND:VEVENT\r\n" for e in events)
    return f"BEGIN:VCALENDAR\r\n{body}END:VCALENDAR\r\n"


def _tools(*events):
    return CalendarTools(lambda: _ical(*events), clock=lambda: NOW)


def _local(text):
    return datetime.strptime(text, "%Y%m%dT%H%M%S").replace(tzinfo=timezone.utc).astimezone()


class CalendarToolsTests(unittest.TestCase):
    def test_lists_single_events_in_order_inside_the_window(self):
        later = _local("20261102T120000").strftime("%d/%m %H:%M")
        sooner = _local("20261031T120000").strftime("%d/%m %H:%M")
        text = _tools(
            "DTSTART:20261102T120000Z\r\nSUMMARY:Depois",
            "DTSTART:20261031T120000Z\r\nSUMMARY:Antes",
            "DTSTART:20270101T120000Z\r\nSUMMARY:Longe",
        ).upcoming({"dias": 7})

        self.assertEqual(text.splitlines(), [f"{sooner} Antes", f"{later} Depois"])

    def test_all_day_and_unfolded_title_and_cancelled(self):
        text = _tools(
            "DTSTART;VALUE=DATE:20261031\r\nSUMMARY:Feriado\r\n  longo",
            "DTSTART:20261031T120000Z\r\nSUMMARY:Cancelado\r\nSTATUS:CANCELLED",
        ).upcoming({})

        self.assertIn("31/10 dia inteiro Feriado longo", text)
        self.assertNotIn("Cancelado", text)

    def test_weekly_rule_with_byday_count_and_exdate(self):
        # Segunda 02/11, quarta 04/11 (excluída) e segunda 09/11; COUNT=3 corta a quarta 11/11.
        event = (
            "DTSTART:20261102T120000Z\r\nSUMMARY:Aula\r\n"
            "RRULE:FREQ=WEEKLY;BYDAY=MO,WE;COUNT=3\r\nEXDATE:20261104T120000Z"
        )

        lines = _tools(event).upcoming({"dias": 14}).splitlines()

        self.assertEqual([line[:5] for line in lines], ["02/11", "09/11"])

    def test_daily_rule_until(self):
        event = (
            "DTSTART:20261030T120000Z\r\nSUMMARY:Remédio\r\nRRULE:FREQ=DAILY;UNTIL=20261101T235959Z"
        )

        self.assertEqual(len(_tools(event).upcoming({"dias": 10}).splitlines()), 3)

    def test_malformed_events_are_skipped_not_fatal(self):
        text = _tools(
            "DTSTART:20261031T120000Z\r\nSUMMARY:Bom",
            "DTSTART:20261031T120000Z\r\nSUMMARY:Ruim\r\nRRULE:FREQ=DAILY;INTERVAL=abc",
            "DTSTART:nao-e-data\r\nSUMMARY:Pior",
            "DTSTART:20261031T120000Z\r\nSUMMARY:Enorme\r\nRRULE:FREQ=DAILY;INTERVAL=99999999999",
            "DTSTART:20261101T120000Z\r\nSUMMARY:Dia\r\nRRULE:FREQ=WEEKLY;BYDAY=XX,MO",
        ).upcoming({"dias": 31})

        self.assertIn("Bom", text)
        self.assertNotIn("Pior", text)

    def test_empty_window_and_invalid_days(self):
        self.assertEqual(_tools().upcoming({}), "nenhum evento no período")
        for bad in (0, 32, "7", True):
            with self.assertRaises(ValueError):
                _tools().upcoming({"dias": bad})

    def test_loader_requires_https_without_credentials(self):
        with tempfile.TemporaryDirectory() as folder:
            for url in ("http://calendar.google.com/x.ics", "https://u:p@calendar.google.com/x"):
                path = Path(folder, "url.txt")
                path.write_text(url, encoding="utf-8")
                with self.assertRaises(ValueError):
                    load_calendar_tools(str(path))
        with self.assertRaises(ValueError):
            load_calendar_tools("inexistente.txt")


if __name__ == "__main__":
    unittest.main()
