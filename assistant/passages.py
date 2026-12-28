"""Local selection of text for the model. Never send the user's question to a web worker."""

import json
import re
from itertools import pairwise
from textwrap import wrap
from unicodedata import normalize


_GENERAL = set("""
    a about all also an and are article as at be by can could describe detailed do does explain
    for from give has have how i in into is it its key main me more of on or overview page please
    points provide read site source summarise summarize summary tell that the their there these
    this to was web website were what when where which who why wikipedia with would you
    after before her him his he she they them these some example examples long tell us that
""".split())
_UNSPACED = re.compile(r"[\u3040-\u30ff\u3400-\u9fff\u0e00-\u0e7f\uac00-\ud7af]+")


def terms(text: str, *, phrases: bool = False) -> set[str]:
    """Include pairs of adjacent characters in scripts with few word boundaries."""
    text = normalize("NFKC", text).casefold()
    tokens = re.findall(r"[^\W_]+", _UNSPACED.sub(" ", text))
    words = {token for token in tokens if len(token) >= 2}
    if phrases:
        # Match related forms in the question and section text, e.g.
        # "commemorated", "commemorative" and "commemoration".
        for token in tokens:
            if len(token) >= 8 and token not in _GENERAL:
                root = re.sub(r"(?:ions?|ing|ive|es|ed|s)$", "", token)
                if len(root) >= 6:
                    words.add(root)
        # Preserve short but significant qualifiers in names such as "Note G".
        words.update(a + " " + b for a, b in pairwise(tokens)
                     if a not in _GENERAL and b not in _GENERAL)
    for run in _UNSPACED.findall(text):
        words.update(run[i:i + 2] for i in range(len(run) - 1))
    return words - _GENERAL


def _size(text: str) -> int:
    return len(json.dumps(text, ensure_ascii=False).encode()) - 2


def _chunks(text: str, width: int):
    """Pack complete sentences together. Only split a sentence if necessary."""
    block = ""
    for sentence in re.split(r"\n+|(?<=[.!?])\s+|(?<=[。！？])", text):
        sentence = " ".join(sentence.split())
        if not sentence:
            continue
        if block and len(block) + len(sentence) + 1 > width:
            yield block
            block = ""
        if len(sentence) > width:
            pieces = wrap(sentence, width=width, break_on_hyphens=False)
            yield from pieces[:-1]
            sentence = pieces[-1]
        block = (block + " " + sentence).strip()
    if block:
        yield block


def select_excerpt(topic: str, text: str, max_bytes: int, *, keep_lead: bool = False) -> str:
    """Return passages in document order within a UTF-8 budget after JSON escaping.

    Rank matches across the entire document. Prefer new aspects of the question.
    For general summaries, sample across the article instead of just its opening.
    """
    text = text.strip()
    if not text or max_bytes <= 0:
        return ""
    if _size(text) <= max_bytes:
        return text

    width = max(1, min(520, max_bytes // 6))
    blocks = list(_chunks(text, width))
    query = terms(topic, phrases=True)
    dates = bool(query & {"year", "years", "date", "dates", "timeline"})
    # Ignore identical blocks (navigation, footers, repeated captions).
    # Headings are often the only place a reference article names a topic.
    # Give the following paragraphs a small local boost without inserting
    # anything into the quoted passages.
    headings = {line.strip() for line in text.splitlines()
                if 2 <= len(line.strip()) <= 64 and not line.endswith((".", "!", "?"))
                and query.intersection(terms(line, phrases=True))} if query else set()
    section_end = -1
    candidates = {}
    seen = set()
    for i, block in enumerate(blocks):
        if block not in seen:
            hits = terms(block, phrases=True) & query if query else set()
            if hits and any(heading in block for heading in headings):
                section_end = i + 8
            candidates[i] = (hits, _size(block), i <= section_end)
            seen.add(block)

    # An article lead typically spans several paragraphs. Keeping only the
    # first chunk can drop the main outcome or the date of an event.
    lead_budget = min(3200, max_bytes // (4 if query else 2))
    lead_end = 0
    if keep_lead:
        for i, block in enumerate(blocks):
            lead_budget -= _size(block) + 1
            if lead_budget < 0 and i:
                break
            lead_end = i + 1

    chosen, covered = set(), set()
    matches = {i: hits for i, (hits, _, _) in candidates.items()}
    distance = [len(blocks)] * len(blocks)
    remaining = max_bytes
    while candidates and remaining > 0:
        def priority(i):
            hits, _, section = candidates[i]
            dated = dates and bool(re.search(r"\b\d{4}\b", blocks[i]))
            # Keep neighboring detail around relevant passages before
            # filling gaps elsewhere in the article.
            adjacent = distance[i] == 1 and any(
                j in chosen and matches[j] for j in (i - 1, i + 1))
            return (i < lead_end, len(hits - covered), len(hits), dated, section, adjacent, distance[i])

        best = max(candidates, key=priority)
        hits, size, _ = candidates.pop(best)
        cost = size + (5 if chosen else 0)  # Longest separator is ' … '.
        if cost > remaining:
            # At this point no other equally long passage will fit.
            candidates = {i: c for i, c in candidates.items() if c[1] + 5 <= remaining}
            continue
        chosen.add(best)
        remaining -= cost
        covered.update(hits)
        for i in candidates:
            distance[i] = min(distance[i], abs(i - best))

    result = []
    for i in sorted(chosen):
        if result:
            result.append(" " if i - 1 in chosen else " … ")
        result.append(blocks[i])
    return "".join(result)
