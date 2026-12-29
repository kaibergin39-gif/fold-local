"""Conservative local suggestions for the chat composer. No tools or file access."""

import calendar
import re
from datetime import date, timedelta

INSTRUCTIONS = """Suggest one local tool for review, or null if none fit.
shift_deadline moves start by days (signed weekdays). count_weekdays uses start and end inclusive.
find_passages looks for a literal phrase in one document. find_project_passages searches multiple files.
summarize_csv profiles a CSV. profile_sheet profiles one spreadsheet.
group_sheet sums value by key in one sheet. compare_sheets compares value across two sheets by key.
compare_documents shows text changes between two documents. read_scan extracts text from an image or PDF.
overlap_hours finds a common working window using start and IANA source_zone and target_zone.
calendar_gaps checks a selected .ics calendar on start. mail_summary reads a selected .eml message.
Only propose the tool and fields supplied by the user. Use YYYY-MM-DD dates.
Use null for other fields. Do not invent dates, column names or phrases.
Files are chosen later. You cannot access accounts, inboxes, or remote services. Never claim a tool ran."""

_MONTHS = {label.lower(): n for names in (calendar.month_name, calendar.month_abbr)
           for n, label in enumerate(names) if n}
_MONTH = "(?:" + "|".join(_MONTHS) + ")"
_DAY = r"(?:[0-9]{1,2})(?:st|nd|rd|th)?"
_DATE = re.compile(
    rf"\b(?:today|tomorrow|yesterday|\d{{4}}-\d{{2}}-\d{{2}}|"
    rf"(?:{_MONTH} {_DAY}|{_DAY} {_MONTH})(?:,? \d{{4}})?)\b"
)
_WEEKDAYS = r"(?:weekdays?|business days?|working days?|workdays?)"
_NUMBERS = "zero one two three four five six seven eight nine ten".split()
_SHIFT = re.compile(r"(?<![\w./-])([+-]?\d+|" + "|".join(_NUMBERS) + rf") {_WEEKDAYS}\b")
_ZONES = {
    "new york": "America/New_York", "chicago": "America/Chicago", "denver": "America/Denver",
    "los angeles": "America/Los_Angeles", "san francisco": "America/Los_Angeles",
    "toronto": "America/Toronto", "vancouver": "America/Vancouver", "utc": "UTC",
    "singapore": "Asia/Singapore", "tokyo": "Asia/Tokyo", "hong kong": "Asia/Hong_Kong",
    "mumbai": "Asia/Kolkata", "delhi": "Asia/Kolkata", "dubai": "Asia/Dubai",
    "sydney": "Australia/Sydney", "melbourne": "Australia/Melbourne", "auckland": "Pacific/Auckland",
    **{city.lower(): "Europe/" + city for city in
       ("London", "Berlin", "Paris", "Rome", "Stockholm", "Copenhagen", "Amsterdam", "Dublin",
        "Lisbon", "Oslo", "Madrid", "Warsaw", "Zurich", "Brussels", "Vienna", "Helsinki")},
}
_ZONE = re.compile(r"\b(?:[A-Za-z_]+(?:/[A-Za-z_]+)+|" + "|".join(_ZONES) + r")\b", re.I)


def _as_date(token: str, today: date) -> date:
    offsets = {"today": 0, "tomorrow": 1, "yesterday": -1}
    if token in offsets:
        return today + timedelta(days=offsets[token])
    if "-" in token:
        return date.fromisoformat(token)
    first, second, *year = token.replace(",", "").split()
    if second in _MONTHS:
        first, second = second, first
    return date(int(year[0]) if year else today.year, _MONTHS[first], int(re.match(r"\d+", second)[0]))


def _month(text: str, today: date) -> tuple[date, date] | None:
    if match := re.search(r"\b(last|this|next) month\b", text):
        offset = {"last": -1, "this": 0, "next": 1}[match[1]]
        year, index = divmod(today.year * 12 + today.month - 1 + offset, 12)
        month = index + 1
    elif match := re.search(rf"\b({_MONTH})(?: (\d{{4}}))?\b", text):
        month, year = _MONTHS[match[1]], int(match[2]) if match[2] else today.year
    else:
        return None
    return date(year, month, 1), date(year, month, calendar.monthrange(year, month)[1])


def _weekday_task(text: str, dates: list[date], today: date) -> dict | None:
    if shift := _SHIFT.search(text):
        if not dates and not re.search(r"\b(add|subtract|move|shift|from now|ago|what (?:day|date))\b", text):
            return None
        n = _NUMBERS.index(shift[1]) if shift[1] in _NUMBERS else int(shift[1])
        if re.search(r"\b(subtract|before|prior to|earlier|ago|backwards?)\b", text):
            n = -abs(n)
        if abs(n) > 3650 or len(dates) > 1:
            return None
        start = dates[0] if dates else None
        if not start and re.search(r"\b(in \d+|ago|from now)\b", text):
            start = today
        return dict(tool="shift_deadline", start=start, days=n)
    if re.search(r"\b(count|how many|number of|between|calculate)\b", text):
        if not dates:
            dates = list(_month(text, today) or ())
        if len(dates) == 2 and dates[0] <= dates[1]:
            return dict(tool="count_weekdays", start=dates[0], end=dates[1])
    return None


def _column(pattern: str, goal: str) -> str | None:
    match = re.search(pattern + r'\s+(?:["“]([^"”]{1,80})["”]|([\w-]{1,80})\b)', goal, re.I)
    if match:
        return match[1] or match[2]
    return None


def _phrase(goal: str) -> str | None:
    for pattern in (
        r'["“]([^"”]{1,128})["”]', r"(?<!\w)['‘]([^'’]{1,128})['’](?!\w)",
        r"\b(?:find|search for|locate|look for) (?:all )?(?:mentions of |occurrences of )?(.{1,128}?) (?:in|across|within) ",
        r"\b(?:files?|documents?|contracts?|folder|project) for (.{1,128}?)[.?]?$",
    ):
        if match := re.search(pattern, goal, re.I):
            return match[1].strip()
    return None


def match_goal(goal: str, today: date) -> dict | None:
    """Only unambiguous tasks get automatic suggestions. Ambiguity stays in chat."""
    goal = " ".join(goal.split())
    text = goal.lower().replace("−", "-")
    text = re.sub(r"^(?:please |(?:could|can|would) you (?:please )?)", "", text)
    if re.search(r"\b(don't|don’t|do not|how (?:do|can|to|would)|explain|tutorial|example|online|web)\b", text):
        return None
    if re.match(r"^(?:can fold |does fold |is it possible |tell me about |what is (?:a |an )?ocr\b)", text):
        return None
    compare = re.search(r"\b(compare|diff|differences?|what (?:has )?changed|show (?:me )?(?:the )?changes)\b", text)
    if re.search(r"\b(spreadsheets?|workbooks?|worksheets?|sheets?|excel|xlsx|csvs?)\b", text):
        if compare or re.search(r"\b(group|sum|total|aggregate)\b.*\bby\b", text):
            return dict(tool="compare_sheets" if compare else "group_sheet",
                        key=_column(r"\b(?:by|key|keyed on|match on)", goal),
                        value=_column(r"\b(?:sum|total|value|amount column|change in)", goal))
        if re.search(r"\b(profile|analy[sz]e|summari[sz]e|inspect|describe|statistics|totals?)\b", text):
            return dict(tool="summarize_csv" if re.search(r"\bcsv\b", text) else "profile_sheet")
    if compare and re.search(r"\b(documents?|contracts?|agreements?|pdfs?|docx|text files?|drafts?)\b", text):
        return dict(tool="compare_documents")
    if (re.match(r"^(?:scan|ocr)\b", text) or re.search(r"\b(?:use|run|apply|perform) ocr\b", text)
            or re.search(r"\bextract text\b.*\bpdf\b", text)) or (
        re.search(r"\b(read|extract|transcribe|convert|recognize|digitize)\b", text)
        and re.search(r"\b(scans?|scanned|photographed|photos?|receipts?|images?|png|jpg|jpeg)\b", text)
    ):
        return dict(tool="read_scan")
    if re.search(r"\beml\b", text) and re.search(r"\b(summari[sz]e|read|extract|review|parse|open|analy[sz]e)\b", text):
        return dict(tool="mail_summary")
    if re.search(r"\b(find|locate|search|look for|mentions?|occurrences?)\b", text) and re.search(
        r"\b(files?|documents?|project|folder|pdfs?|docx|contracts?|agreements?|passages?)\b", text
    ):
        multiple = re.search(r"\b(files|documents|project|folder|pdfs|contracts|agreements)\b", text)
        return dict(tool="find_project_passages" if multiple else "find_passages",
                    phrase=_phrase(goal))
    try:
        dates = [_as_date(token, today) for token in _DATE.findall(text)]
        start = dates[0] if len(dates) == 1 else None
        if re.search(r"\b(ics|calendar file|exported calendar)\b", text) and re.search(
            r"\b(free|openings?|gaps?|availability|find|available)\b", text
        ):
            return dict(tool="calendar_gaps", start=start)
        if re.search(r"\b(overlaps?|shared|common|meeting)\b", text):
            zones = [_ZONES.get(city.lower(), city) for city in _ZONE.findall(goal)]
            if len(zones) == 2 and all(len(zone) <= 64 for zone in zones):
                return dict(tool="overlap_hours", start=start, source_zone=zones[0], target_zone=zones[1])
        if re.search(rf"\b{_WEEKDAYS}\b", text):
            return _weekday_task(text, dates, today)
    except (ValueError, OverflowError):
        # Invalid dates and shifts are left for explicit manual selection.
        return None
    return None
