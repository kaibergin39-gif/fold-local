"""Local desk tools exercise only generated documents and calendar snapshots."""

import unittest
from datetime import date
from email.message import EmailMessage
from unittest.mock import patch

from pydantic import ValidationError

from assistant import connectors
from assistant.desk_tools import (
    CalendarGaps, Document, FindProjectPassages, MailSummary, OverlapHours,
    calendar_gaps, find_project_passages, mail_summary, overlap_hours,
)

DAY = date(2027, 3, 18)
ZONE = "Europe/London"


def calendar(*entries):
    return "\r\n".join([
        "BEGIN:VCALENDAR", "VERSION:2.0",
        *(f"BEGIN:VEVENT\r\n{entry}\r\nEND:VEVENT" for entry in entries),
        "END:VCALENDAR", "",
    ])


def email(plain=True):
    message = EmailMessage()
    message["Subject"] = "April débrief"
    message["From"] = "Sender <sender@example.org>"
    if plain:
        message.set_content("Could you check the quote?\n> Old reply", cte="base64")
    message.add_alternative(
        '<html><head><title>Hidden</title></head><body>Please check HTML.'
        '<script>malicious()</script><img src="https://invalid.example/private">'
        '<p hidden>Tracking</p></body></html>', subtype="html",
    )
    message.add_attachment("Private attachment", filename="secret.txt")
    return message.as_bytes().decode()


class DeskTests(unittest.TestCase):
    def test_daylight_saving_gap_changes_overlap(self):
        spring = overlap_hours(DAY, ZONE, "America/New_York")
        self.assertIn("240 minutes", spring)
        self.assertIn("13:00–17:00", spring)
        self.assertIn("09:00–13:00", spring)
        self.assertIn("180 minutes", overlap_hours(date(2027, 4, 12), ZONE, "America/New_York"))
        self.assertIn("No overlap", overlap_hours(DAY, ZONE, "Asia/Tokyo"))
        dateline = overlap_hours(DAY, "Pacific/Auckland", "Pacific/Honolulu")
        self.assertIn("Pacific/Honolulu · 2027-03-17", dateline)
        self.assertIn("Check", overlap_hours(DAY, "bad/zone", ZONE))

    def test_ics_midnight_and_overlapping_blocks_no_event_metadata(self):
        raw = calendar(
            "DTSTART:20270317T230000Z\nDTEND:20270318T090030Z",
            "DTSTART;TZID=America/New_York:20270318T090000\nDTEND;TZID=America/New_York:20270318T100000",
            "DTSTART:20270318T133000\nDURATION:PT1H30M\nSUMMARY:Private event\nATTENDEE:private@example.org",
            "DTSTART;VALUE=DATE:20270318\nTRANSP:TRANSPARENT",
            "DTSTART;VALUE=DATE:20270318\nSTATUS:CANCELLED",
        )
        result = calendar_gaps(raw, DAY, ZONE)
        self.assertIn("09:01–13:00 · 239 min", result)
        self.assertIn("15:00–17:00 · 120 min", result)
        self.assertNotIn("Private", result)
        self.assertNotIn("example.org", result)

    def test_ics_all_day_event_and_exclusive_end(self):
        for value in ("DTSTART;VALUE=DATE:20270318", "DTSTART;VALUE=DATE:20270316\nDTEND;VALUE=DATE:20270319",
                      "DTSTART;VALUE=DATE:20270317\nDURATION:P2D"):
            self.assertIn("No openings", calendar_gaps(calendar(value), DAY, ZONE))
        past = calendar("DTSTART;VALUE=DATE:20270315\nDTEND;VALUE=DATE:20270318")
        self.assertIn("480 min", calendar_gaps(past, DAY, ZONE))

    def test_incomplete_or_unsupported_calendar_does_not_invent_free_time(self):
        for invalid in (
            "bad", calendar("DTSTART;TZID=Nowhere/X:20270318T100000\nDURATION:PT1H"),
            calendar("DTSTART:20270318T100000"), calendar("DTSTART:20270318T100000\nDURATION:PT0M"),
            calendar("DTSTART:20270318T100000Z\nDTEND:20270318T090000Z"), calendar()[:-4],
            calendar("DTSTART:20270318T100000Z\nDTEND:20270318T190000Z\nRRULE:FREQ=DAILY"),
            calendar("DTSTART:20270318T100000Z\nRECURRENCE-ID:20270318T100000Z"),
            calendar("DTSTART;TZID=Europe/London:20270328T013000\nDURATION:PT1H"),
        ):
            result = calendar_gaps(invalid, DAY, ZONE)
            self.assertNotIn("09:00", result)
            self.assertNotIn("busy", result)

    def test_email_prefers_plain_text_and_skips_attachments_and_remote_content(self):
        with patch("socket.socket.connect", side_effect=AssertionError("unexpected network")):
            plain = mail_summary(email())
            html = mail_summary(email(False))
        self.assertIn("April débrief", plain)
        self.assertIn("Could you check the quote?", plain)
        self.assertNotIn("HTML", plain)
        self.assertIn("Please check HTML.", html)
        for hidden in ("Private attachment", "secret.txt", "invalid.example", "malicious", "Hidden", "Tracking"):
            self.assertNotIn(hidden, plain + html)
        self.assertIn("valid .eml", mail_summary("Invalid message"))

    def test_file_excerpt_bounds_and_literal_matching(self):
        files = [Document(name=f"{n}.txt", text="Other\nTotal[0] " * 300) for n in range(6)]
        result = find_project_passages(files, "total[0]")
        self.assertIn("1800 literal matches", result)
        self.assertEqual(result.count("Line 2 ·"), 6)
        self.assertEqual(result.count("Line 3 ·"), 6)
        self.assertNotIn("Line 4 ·", result)
        self.assertLessEqual(len(result), 8192)

    def test_argument_validation(self):
        for model, kwargs in [
            (CalendarGaps, dict(tool="calendar_gaps", name="c.txt", text="Private", start=DAY, source_zone=ZONE)),
            (MailSummary, dict(tool="mail_summary", name="a/x.eml", text="Hi")),
            (OverlapHours, dict(tool="overlap_hours", start=DAY, source_zone="../zone", target_zone="UTC")),
            (FindProjectPassages, dict(tool="find_project_passages", phrase="hi",
                                       files=[dict(name="x", text="a"*20_000)]*3)),
        ]:
            with self.assertRaises(ValidationError):
                model(**kwargs)


class DeskServerTests(unittest.IsolatedAsyncioTestCase):
    async def test_real_stdio_with_nested_documents_calendar_mail_and_timezones(self):
        files = [Document(name=f"{n}.txt", text="Budget\nTotal") for n in range(2)]
        fixtures = [
            (FindProjectPassages(tool="find_project_passages", files=files, phrase="Total"), "2 literal matches"),
            (CalendarGaps(tool="calendar_gaps", name="office.ics", text=calendar("DTSTART;VALUE=DATE:20270318"),
                          start=DAY, source_zone=ZONE), "No openings"),
            (MailSummary(tool="mail_summary", name="mock.eml", text=email(False)), "April débrief"),
            (OverlapHours(tool="overlap_hours", start=DAY, source_zone=ZONE, target_zone="America/New_York"),
             "240 minutes"),
        ]
        for call, expected in fixtures:
            with self.subTest(tool=call.tool):
                self.assertIn(expected, await connectors.invoke(call))
