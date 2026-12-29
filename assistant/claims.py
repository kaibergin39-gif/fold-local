"""Local checks for common factual changes in source-based writing.

These deterministic, English-oriented checks can detect a conflict. They cannot
establish entailment. Never cache user text or include it in a retry message.
"""
from collections import defaultdict
from dataclasses import dataclass
import re
from unicodedata import normalize

from .passages import terms


def _aliases(*groups: str) -> dict[str, str]:
    return {word: group.split()[0] for group in groups for word in group.split()}


# Keep opposite meanings separate even if every entity and figure is identical.
_VERBS = _aliases(
    "rise rises rising rose risen increase increases increased increasing growth grew grow grows "
    "gain gains gained raise raises raised higher climbed",
    "fall falls falling fell fallen drop drops dropped decline declined declines decrease decreases "
    "decreased reduce reduces reduced reducing reduction cut cuts lower lowered",
    "planned plan plans expected pending scheduled proposed intends anticipated projected forecast",
    "completed complete finished delivered done finalized finalised launched implemented achieved",
    "approve approves approved authorize authorized authorise authorised accepted granted",
    "reject rejects rejected denied deny refused blocked vetoed",
    "draft drafts drafted prepare prepares prepared write writes wrote written compose composed",
    "review reviews reviewed inspect inspected check checks checked",
    "own owns owned owner manages manage leads runs",
    "send sends sent share shares shared email emails emailed forward forwards forwarded",
    "support supports supported supporting",
    "require requires required requiring",
)
_OPPOSITES = ({"rise", "fall"}, {"planned", "completed"}, {"approve", "reject"})
_ACTIONS = {"draft", "approve", "reject", "review", "send"}
_UNITS = _aliases(
    "usd $ dollar dollars", "gbp £ pound pounds sterling", "eur € euro euros", "jpy ¥ yen",
    "kg kilogram kilograms", "g gram grams", "mg milligram milligrams",
    "km kilometer kilometers kilometre kilometres", "m meter meters metre metres",
    "cm centimeter centimeters centimetre centimetres", "mm millimeter millimeters millimetre millimetres",
    "mile miles", "gb gigabytes gigabyte", "mb megabytes megabyte", "tb terabytes terabyte",
    "hour hr hrs hours", "minute min minutes", "second seconds", "day days", "week weeks",
    "month months", "year years", "% percent", "thousand", "million", "billion",
)
_CURRENCY = {"usd", "gbp", "eur", "jpy"}
_RATE = _aliases("day daily", "week weekly", "month monthly", "quarter quarterly", "year annually yearly annual")
_NEGATIVE = {"not", "no", "never", "neither", "without", "lack", "lacks", "lacking", "lacked",
             "avoid", "avoids", "avoiding", "avoided"}
_DAYS = set("monday tuesday wednesday thursday friday saturday sunday".split())
_MONTHS = set("january february march april may june july august september october november december".split())
_FILLERS = set("will shall had did has have is does would costs cost says reported reports report "
               "based according about sources source excerpts excerpt answer from each still only".split())
_BOUNDARY = re.compile(r"[;\n]+|(?<=[.!?])\s+|\s+(?:and|whereas|while|but)\s+(?!a half\b)", re.I)
_TOKEN = re.compile(r"\d+(?:[.,]\d+)*|[^\W\d_]+|[£$€¥%]|(?<!\w)-(?=[£$€¥]?\d)")
_CITATION = re.compile(r"\[[ \t]*(\d+(?:[ \t]*,[ \t]*\d+)*)[ \t]*\]")
_CITATION_RUN = re.compile(r"(?:" + _CITATION.pattern + r"[ \t]*)+")
_LIST = re.compile(r"(?m)^[ \t]*(?:#+\s*)?\d+[.)]\s+")
_FIGURES = re.compile(r"(?<![\w.])\d+(?:[.,]\d+)*%?(?!\w)")
_WORDS = ("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen "
          "fifteen sixteen seventeen eighteen nineteen twenty")
_WORD_VALUES = {v: str(k) for k, v in enumerate(_WORDS.split())}
_SPELLED = re.compile(r"\b(" + "|".join(_WORD_VALUES) + r")( and a half)?\b", re.I | re.ASCII)


def _numbers(value: str) -> set[str]:
    # Ordered list markers are structure. They are not factual quantities.
    value = re.sub(r"(?<=\d)\s*(?:percent\b|%)", "%", _LIST.sub("", value), flags=re.I)
    return {re.sub(r",(?=\d{3}\b)", "", n) for n in _FIGURES.findall(value)}


def unsupported_figures(claim: str, source: str) -> set[str]:
    """Match equivalent notation such as 'two and a half' and '2.5', without unit conversion."""
    numbers = _numbers(source)
    for match in _SPELLED.finditer(source):
        numbers.add(_WORD_VALUES[match[1].casefold()] + (".5" if match[2] else ""))
    return _numbers(claim) - numbers


def _clean(text: str) -> str:
    text = normalize("NFKC", text).casefold().replace("−", "-").replace("’", "'")
    text = re.sub(r"n't\b|\bcannot\b|\bfailed to\b", " not", text)
    text = re.sub(r"\b(?:removes?|eliminates?) (?:the |any )?need for\b", "without", text)
    text = re.sub(r"\bnot only\b", "", text)
    # "Shared" following a determiner or preposition describes a resource,
    # whereas "Dana shared the file" is an action with an actor and recipient.
    text = re.sub(r"\b(a|an|the|for|with|in|of|using|when|where) shared (?=[a-z])", r"\1 communal ", text)
    text = re.sub(r"\b(up|down) (?=(?:by )?\d)", lambda m: "rise " if m[1] == "up" else "fall ", text)
    text = re.sub(r",(?=\d{3}\b)", "", text)
    return _LIST.sub("", text)


def _amounts(words):
    """Keep local units and currency bound to their value, not the whole page."""
    for i, word in enumerate(words):
        if not word[0].isdigit():
            continue
        after = words[i+1:i+3]
        units = {_UNITS[w] for w in after[:1] if w in _UNITS}
        for prefix in reversed(words[max(0, i-2):i]):
            if _UNITS.get(prefix) in _CURRENCY:
                units.add(_UNITS[prefix])
            elif prefix == "-":
                units.add("negative")
            else:
                break
        # A scale can precede a currency or another unit, e.g. 13 million euros.
        if len(after) > 1 and units & {"thousand", "million", "billion"} and after[1] in _UNITS:
            units.add(_UNITS[after[1]])
        yield word, units


@dataclass
class _Span:
    words: list[str]
    anchors: set[str]
    verbs: set[str]
    amounts: dict[str, set[str]]
    rate: set[str]

    @classmethod
    def parse(cls, text):
        words = _TOKEN.findall(text)
        verbs = {_VERBS[w] for w in words if w in _VERBS}
        anchors = terms(text) - _VERBS.keys() - _UNITS.keys() - _NEGATIVE - _FILLERS - _DAYS
        anchors = {w for w in anchors if not w.isdigit() and w not in _RATE}
        rate = {_RATE[w] for i, w in enumerate(words) if w in _RATE and (
            w.endswith("ly") or w == "annual" or (i and words[i-1] in {"per", "each", "a", "every"}))}
        return cls(words, anchors, verbs, dict(_amounts(words)), rate)

    def parties(self, relation: str):
        """Keep the actor on the actor side in active and passive constructions."""
        i = next(i for i, w in enumerate(self.words) if _VERBS.get(w) == relation)
        left, right = self.words[:i], self.words[i+1:]
        if self.words[i] == "owner" and "of" not in right:
            left, right = right, left
        if "by" in right and set(left) & {"was", "is", "were", "be", "been", "being", "are"}:
            j = right.index("by")
            if j+1 < len(right) and right[j+1] not in _DAYS | _MONTHS and not right[j+1][0].isdigit():
                left, right = right[j+1:], left + right[:j]
        return self.anchors.intersection(left), self.anchors.intersection(right)

    def recipient(self):
        i = next(i for i, w in enumerate(self.words) if _VERBS.get(w) == "send")
        if "to" in self.words[i+1:]:
            return next((w for w in self.words[self.words.index("to", i+1)+1:] if w in self.anchors), None)

    def negates(self, words: set[str], verbs: set[str]) -> bool:
        # An unrelated negative phrase in a long sentence must not reverse the
        # fact being summarized. Look for its predicate near the negator.
        for i, token in enumerate(self.words):
            if token not in _NEGATIVE:
                continue
            # "A is not comparable to B" negates the comparison, not the
            # description of B that follows it.
            if (self.words[i+1:i+3] == ["comparable", "to"] or
                    self.words[i+1:i+4] == ["directly", "comparable", "to"]) and "comparable" not in words:
                continue
            if any(w in words or _VERBS.get(w) in verbs for w in self.words[i+1:i+6]):
                return True
            # "The features are not supported" can be restated as
            # "the product lacks the features", with the noun on the other side.
            if (i > 1 and self.words[i-1] in {"is", "are", "was", "were"} and
                    self.words[i+1:i+2] in (["supported"], ["included"], ["available"], ["required"]) and
                    words.intersection(self.words[max(0, i-4):i-1])):
                return True
        return False

    def measure(self):
        # Figures are checked against the entire citation. A *local* allocation
        # conflict also needs comparable quantities on both sides. A date, a
        # flight number and a timestamp often come from different sentences.
        measured = [(n, units) for n, units in self.amounts.items() if units]
        if measured:
            return measured[0] if len(measured) == 1 else None
        if len(self.amounts) == 1 and not _MONTHS.intersection(self.words):
            number = next(iter(self.amounts))
            i = self.words.index(number)
            # A decade such as "the 1960s" is not a particular year.
            if re.fullmatch(r"[12]\d{3}", number) and self.words[i+1:i+2] == ["s"]:
                return None
            return number, set()


def _compare(claim: _Span, source: _Span) -> str | None:
    for group in _OPPOSITES:
        a, b = group & claim.verbs, group & source.verbs
        if a and b and a.isdisjoint(b):
            return "Check the direction of change, decision or completion status."
    shared = claim.verbs & source.verbs
    anchors = claim.anchors & source.anchors
    shared_values = claim.amounts.keys() & source.amounts.keys()
    same_subject = len(anchors) >= 2
    if same_subject and claim.verbs & _ACTIONS and source.verbs & _ACTIONS and not shared & _ACTIONS:
        return "Keep the original action with its subject."
    if shared or shared_values or same_subject:
        matches = anchors | shared_values
        if claim.negates(matches, shared) != source.negates(matches, shared):
            return "Keep negations and qualifications from the source."
    for verb in shared & (_ACTIONS | {"own"}):
        actor, obj = claim.parties(verb)
        who, what = source.parties(verb)
        if (actor and who and actor.isdisjoint(who) and obj & what
                or actor & who and obj - what and what - obj and verb == "own"):
            return "Check which person is responsible for each item."
        if verb == "send":
            recipient, original = claim.recipient(), source.recipient()
            if recipient and original and recipient != original:
                return "Check the recipient of the message or document."
    if claim.rate and source.rate and claim.rate.isdisjoint(source.rate):
        return "Keep the original time period or frequency."
    for value, units in claim.amounts.items():
        if value in source.amounts and units != source.amounts[value]:
            return "Keep the original units, sign, currency and scale with each value."
    actual, original = claim.measure(), source.measure()
    if actual and original and actual[1] == original[1] and actual[0] != original[0]:
        return "Match each figure to the right item in the source."
    if shared:
        for dates in (_DAYS, _MONTHS):
            if dates.intersection(source.words) and not dates.intersection(claim.words) <= dates.intersection(source.words):
                return "Keep each commitment with its deadline."
    return None


def contradiction(claim: str, evidence: str) -> str | None:
    """Compare each clause with the closest source clause, keyed by subject before value."""
    claim = _clean(_CITATION.sub("", claim))
    evidence = _clean(evidence)
    if claim.strip() == evidence.strip():
        return None
    # Index once per call, never across vault sessions. Split coordinated clauses
    # so another fact in the same source cannot license a swapped figure or owner.
    sources = [_Span.parse(s) for s in _BOUNDARY.split(evidence) if s.strip()]
    index = defaultdict(set)
    for i, span in enumerate(sources):
        for anchor in span.anchors | span.amounts.keys():
            index[anchor].add(i)
    for clause in _BOUNDARY.split(claim):
        if not clause.strip():
            continue
        row = _Span.parse(clause)
        ids = set().union(*(index.get(k, ()) for k in row.anchors))
        if not ids:
            ids = set().union(*(index.get(k, ()) for k in row.amounts))
        if not ids:
            continue

        def score(span):
            # Support and requirement predicates were formerly ordinary word
            # anchors. Preserve their weight without letting a matching action
            # on a different subject outrank the subject being checked.
            shared = span.verbs & row.verbs
            return (len(span.anchors & row.anchors) + len(shared & {"support", "require"}), len(shared),
                    len(span.amounts.keys() & row.amounts.keys()))
        best = max(score(sources[i]) for i in ids)
        problems = [_compare(row, sources[i]) for i in sorted(ids) if score(sources[i]) == best]
        if all(problems):
            return problems[0]
    return None


def project_conflict(text: str, excerpts: list[str]) -> str | None:
    """Check each claim with its own references, grouping [1][2], [1] [2] and [1, 2]."""
    start = 0
    for ref in _CITATION_RUN.finditer(text):
        ids = re.findall(r"\d+", ref[0])
        if any(len(i) > 6 or not 1 <= int(i) <= len(excerpts) for i in ids):
            return "Use only the reference numbers supplied for this answer."
        clause = text[start:ref.start()]
        source = "\n".join(excerpts[int(i)-1] for i in dict.fromkeys(ids))
        if unsupported_figures(clause, source):
            return "Check the figures against the cited source."
        if not _numbers(clause) and not terms(clause) & terms(source):
            return "Use a supporting excerpt for each citation."
        if issue := contradiction(clause, source):
            return issue
        start = ref.end()
    # A trailing sentence can still reverse the cited fact. Check it against
    # the last cited passages, without forcing a citation on ordinary prose.
    if start and text[start:].strip(" \t\r\n.!?,"):
        return contradiction(text[start:], source)
    return None


def task_conflict(task: str, quote: str) -> bool:
    """Never promote a different operation on the same document into a verified task."""
    requested = _Span.parse(_clean(task))
    available = _Span.parse(_clean(quote))
    if not terms(task) & terms(quote) or unsupported_figures(task, quote):
        return True
    if (requested.verbs & _ACTIONS) - available.verbs:
        return True
    if requested.anchors - available.anchors:
        return True
    return bool(contradiction(task, quote))


def owner_conflict(owner: str, quote: str) -> bool:
    """A recipient named after an explicit commitment is not its owner."""
    clause = _clean(quote)
    if " will " in clause:
        return not re.search(r"(?<!\w)" + re.escape(_clean(owner)) + r"(?!\w)", clause.partition(" will ")[0])
    return False
