"""Read-only MCP tools for selected text, exported messages and calendar snapshots."""

import re
from datetime import UTC, date, datetime, time, timedelta
from email import policy
from email.parser import BytesParser
from typing import Annotated, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, ConfigDict, Field, model_validator


class Arguments(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)


class Document(Arguments):
    name: str = Field(min_length=1, max_length=255, pattern=r"^[^/\\\x00-\x1f]+$")
    text: str = Field(min_length=1, max_length=24_000, pattern=r"\S")


class FindProjectPassages(Arguments):
    tool: Literal["find_project_passages"]
    files: list[Document] = Field(min_length=2, max_length=6)
    phrase: str = Field(min_length=1, max_length=128, pattern=r"\S")

    @model_validator(mode="after")
    def check_size(self):
        if sum(len(file.text) for file in self.files) > 48_000:
            raise ValueError("Choose shorter files.")
        return self


class MailSummary(Document):
    tool: Literal["mail_summary"]
    name: str = Field(max_length=255, pattern=r"(?i)^[^/\\\x00-\x1f]+\.eml$")


Zone = Annotated[str, Field(max_length=64, pattern=r"^[a-zA-Z0-9_+-]+(?:/[a-zA-Z0-9_+-]+)*$")]
Day = Annotated[date, Field(ge=date(2, 1, 1), le=date(9998, 12, 31))]


class CalendarGaps(Document):
    tool: Literal["calendar_gaps"]
    name: str = Field(max_length=255, pattern=r"(?i)^[^/\\\x00-\x1f]+\.ics$")
    start: Day
    source_zone: Zone


class OverlapHours(Arguments):
    tool: Literal["overlap_hours"]
    start: Day
    source_zone: Zone
    target_zone: Zone


def find_project_passages(files: list[Document], phrase: str) -> str:
    """Search the selected documents, showing up to two literal excerpts per file."""
    pattern = re.compile(re.escape(phrase), re.I)
    sections = []
    total = 0
    for index, file in enumerate(files, 1):
        excerpts = []
        count = 0
        for match in pattern.finditer(file.text):
            count += 1
            if count <= 2:
                line = file.text.count("\n", 0, match.start()) + 1
                excerpt = file.text[max(0, match.start() - 80):match.end() + 80]
                excerpts.append(f"Line {line} · {excerpt.strip()}")
        total += count
        heading = f"[{index}] {file.name} · {count} {'match' if count == 1 else 'matches'}"
        sections.append("\n".join([heading, *excerpts]))
    return "\n\n".join([
        f"{total} literal {'match' if total == 1 else 'matches'} in {len(files)} selected files"
        " · Up to two excerpts per file",
        *sections,
    ])


def mail_summary(text: str) -> str:
    """Extract headers, possible requests and an excerpt of an exported message. No external loads."""
    try:
        message = BytesParser(policy=policy.default).parsebytes(text.removeprefix("\ufeff").encode())
        if not any(key in message for key in ("Subject", "From", "To", "Date", "Message-ID")):
            raise ValueError
        body = message.get_body(preferencelist=("plain", "html"))
        if body is None or body.get_filename() is not None or body.is_attachment():
            return "This message has no readable body. Attachments are excluded."
        content = body.get_content()
        if body.get_content_type() == "text/html":
            # Use only the bundled, non-fetching HTML parser. Never render HTML in the client.
            from bs4 import BeautifulSoup
            soup = BeautifulSoup(content, "html.parser")
            for tag in soup.select("script, style, head, template, noscript, [hidden]"):
                tag.decompose()
            content = soup.get_text("\n")
        headers = [f"{key} · {' '.join(str(message[key]).split())[:240]}"
                   for key in ("Subject", "From", "Date") if key in message]
    except (ValueError, TypeError, LookupError, RecursionError, UnicodeError, AttributeError):
        return "Could not read the exported message. Choose a valid .eml with a plain text or HTML body."
    lines = [" ".join(line.split()) for line in content.splitlines() if line.strip()]
    requests = [line[:280] for line in lines if not line.startswith(">")
                and re.search(r"\?|\b(?:please|by tomorrow|action required|due|deadline)\b", line, re.I)]
    if requests:
        headers.append("\nPossible requests · Check against the original message")
        headers.extend(f"• {line}" for line in requests[:5])
    excerpt = "\n".join(lines)
    headers.extend(["\nMessage excerpt · Attachments excluded", excerpt[:2800] + ("…" if len(excerpt) > 2800 else "")])
    return "\n".join(headers)


def _zone(key: str) -> ZoneInfo:
    if not re.fullmatch(r"[a-zA-Z0-9_+-]+(?:/[a-zA-Z0-9_+-]+)*", key) or len(key) > 64:
        raise ValueError("Invalid zone")
    return ZoneInfo(key)


def _instant(local: datetime, zone: ZoneInfo) -> datetime:
    # A clock change can skip or repeat a wall time. Decline rather than guess.
    first = local.replace(tzinfo=zone, fold=0)
    if first.utcoffset() != first.replace(fold=1).utcoffset():
        raise ValueError("Ambiguous wall time")
    return first.astimezone(UTC)


def _workday(day: date, zone: ZoneInfo) -> tuple[datetime, datetime]:
    return _instant(datetime.combine(day, time(9)), zone), _instant(datetime.combine(day, time(17)), zone)


def overlap_hours(start: date, source_zone: str, target_zone: str) -> str:
    """Find overlapping 09:00–17:00 working hours for a date in the first time zone."""
    try:
        source, target = _zone(source_zone), _zone(target_zone)
        begin, finish = _workday(start, source)
        lines = [f"09:00–17:00 working hours · {start} in {source_zone}"]
        # The target can be on another local date, e.g. across the international date line.
        day = begin.astimezone(target).date()
        while day <= finish.astimezone(target).date():
            other_begin, other_finish = _workday(day, target)
            left, right = max(begin, other_begin), min(finish, other_finish)
            if left < right:
                lines.append(f"{(right - left) // timedelta(minutes=1)} minutes of overlap")
                for zone in (source, target):
                    lines.append(f"{zone} · {left.astimezone(zone):%Y-%m-%d %H:%M}–{right.astimezone(zone):%H:%M}")
            day += timedelta(days=1)
    except (ZoneInfoNotFoundError, ValueError, OverflowError):
        return "Check the date and both IANA time zones, for example Europe/London and America/New_York."
    if len(lines) == 1:
        lines.append(f"No overlap with {target_zone}.")
    lines.append("Assumes both locations work that day. No calendars or holidays were checked.")
    return "\n".join(lines)


def _events(text: str):
    """Read only the time and availability fields of standalone VEVENTs."""
    stack = []
    closed = False
    event = {}
    content = text.removeprefix("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    for line in re.sub(r"\n[ \t]", "", content).splitlines():
        if not line:
            continue
        header, colon, value = line.partition(":")
        field = header.partition(";")[0].upper()
        if not colon or closed:
            raise ValueError
        if field == "BEGIN":
            part = value.upper()
            if (not stack and part != "VCALENDAR") or part == "VFREEBUSY":
                raise ValueError
            if part == "VEVENT":
                if stack != ["VCALENDAR"]:
                    raise ValueError
                event = {}
            stack.append(part)
        elif not stack:
            raise ValueError
        elif field == "END":
            if stack.pop() != value.upper():
                raise ValueError
            if value.upper() == "VEVENT":
                yield event
            closed = not stack
        elif stack[-1] == "VEVENT":
            if field in {"RRULE", "EXRULE", "RDATE", "EXDATE", "RECURRENCE-ID"}:
                raise NotImplementedError
            if field in {"DTSTART", "DTEND", "STATUS", "TRANSP", "DURATION"}:
                if field in event:
                    raise ValueError
                event[field] = (header, value)
    if stack or not closed:
        raise ValueError


def _timestamp(header: str, value: str, local: ZoneInfo) -> tuple[datetime, bool]:
    params = {}
    for pair in header.split(";")[1:]:
        key, val = pair.split("=", 1)
        if key.upper() not in ("TZID", "VALUE") or key.upper() in params:
            raise ValueError
        params[key.upper()] = val.strip('"')
    kind = params.get("VALUE", "DATE-TIME").upper()
    if kind == "DATE" and "TZID" not in params and re.fullmatch(r"\d{8}", value):
        return _instant(datetime.strptime(value, "%Y%m%d"), local), True
    if kind != "DATE-TIME" or not re.fullmatch(r"\d{8}T\d{6}Z?", value):
        raise ValueError
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is not None:
        if "TZID" in params:
            raise ValueError
        return parsed, False
    zone = _zone(params["TZID"]) if "TZID" in params else local
    return _instant(parsed, zone), False


def _busy_period(event: dict, local: ZoneInfo) -> tuple[datetime, datetime]:
    start, all_day = _timestamp(*event["DTSTART"], local)
    if "DURATION" in event and "DTEND" in event:
        raise ValueError
    if all_day and "DTEND" not in event:
        match = re.fullmatch(r"P(\d{1,5})([DW])", event.get("DURATION", ("", "P1D"))[1])
        if not match:
            raise ValueError
        span = int(match[1]) * (7 if match[2] == "W" else 1)
        day = start.astimezone(local).date() + timedelta(days=span)
        end = _instant(datetime.combine(day, time()), local)
    elif "DURATION" in event:
        match = re.fullmatch(r"PT(?:(\d{1,5})H)?(?:(\d{1,5})M)?(?:(\d{1,5})S)?", event["DURATION"][1])
        if not match:
            raise ValueError
        h, m, s = (int(value or 0) for value in match.groups())
        end = start + timedelta(hours=h, minutes=m, seconds=s)
    elif "DTEND" in event:
        end, end_all_day = _timestamp(*event["DTEND"], local)
        if end_all_day != all_day:
            raise ValueError
    else:
        raise ValueError
    if end <= start:
        raise ValueError
    return start, end


def calendar_gaps(text: str, start: date, source_zone: str) -> str:
    """Compute free times in a selected .ics snapshot, without exposing event content."""
    try:
        local = _zone(source_zone)
        begin, finish = _workday(start, local)
        busy = []
        for event in _events(text):
            if event.get("STATUS", ("", ""))[1].upper() == "CANCELLED":
                continue
            if event.get("TRANSP", ("", ""))[1].upper() == "TRANSPARENT":
                continue
            left, right = _busy_period(event, local)
            if left < finish and right > begin:
                busy.append((max(begin, left), min(finish, right)))
    except NotImplementedError:
        return "Recurring events detected. Export individual occurrences before checking availability."
    except (ValueError, KeyError, OverflowError):
        return "Could not check every event. Use a valid .ics export with explicit times and IANA time zones."
    cursor, slots = begin, []
    for left, right in [*sorted(busy), (finish, finish)]:
        # Offer only whole minutes, never time covered by part of an event.
        first = cursor.replace(second=0) + timedelta(minutes=int(bool(cursor.second)))
        last = left.replace(second=0)
        if first < last:
            minutes = (last - first) // timedelta(minutes=1)
            slots.append(f"{first.astimezone(local):%H:%M}–{last.astimezone(local):%H:%M} · {minutes} min")
        cursor = max(cursor, right)
    return "\n".join([
        f"{start} · {source_zone} · 09:00–17:00",
        f"{len(busy)} busy {'event' if len(busy) == 1 else 'events'} · Selected export only. Other calendars were not checked.",
        *(slots or ["No openings of at least one minute."]),
    ])
