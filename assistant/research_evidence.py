"""Pack the most useful parts of the source cards for one local writing pass."""

import json
import re

from .passages import select_excerpt, terms

# Keep the longer passages in the browser. Feeding every hit to the writer
# spends most of a small Mac's time on prompt processing, including site menus.
PROMPT_BYTES = 3_600
_MAX_PAGES = 5
_MENU = re.compile(
    r"skip to (?:main|content)|cookie preferences|all rights reserved|"
    r"sign (?:up|in) (?:to|for)|table of contents|join (?:us|our)|"
    r"share (?:on|this)|subscribe (?:to|now)|terms of (?:use|service)|https?://|\.{4,}|"
    r"document availability|copy to clipboard|\bBibTeX\b|citation formats|\b(?:conference|article) ·|"
    r"\b\w{1,32}\s*=\s*[{]|\bmin read\b|technical report ·|\bdoi:|\bOSTI ID:", re.I)
_COMMON = set("how work works using compare comparison between vs versus differences different".split())
_DEFINITION = re.compile(r"\b(is an?|are (?:an?|the)|provides?|allows?|supports?|designed (?:to|for)|"
                         r"intended (?:to|for)|enables?|offers?|requires?|can (?:use|run|be))\b", re.I)


def _size(txt):
    return len(json.dumps(txt, ensure_ascii=False, separators=(",", ":")).encode())


def focus(topic, excerpt, budget, targets):
    """Select complete sentences with new details, then restore their reading order."""
    excerpt = excerpt.strip()
    if _size(excerpt) <= budget:
        return excerpt
    query = terms(topic) - _COMMON
    how = bool(re.search(r"\b(how|work|works|mechanism|process)\b", topic, re.I))
    requested = [s for s, _ in targets] + [f for _, f in targets if f]
    fields = {f.casefold() for f in requested}
    rows = []
    # Soft line breaks in PDFs are not sentence boundaries. Preserve explicit
    # omissions from an earlier pass, even when both neighbouring lines win.
    excerpt = re.sub(r"(?<!\n)\n(?!\n)", " ", excerpt)
    lines = re.split(r" (…) |\n+|(?<!\be\.g\.)(?<!\bi\.e\.)(?<=[.!?])\s+(?=[A-Z0-9“])|(?<=[。！？])", excerpt)
    context_end = -1
    for i, line in enumerate(s for s in lines if s is not None):
        line = " ".join(line.split())
        if line == "…":
            context_end = -1
        cost = _size(line) + 3
        if cost > budget or _MENU.search(line):
            continue
        named = {field for field in fields if field in line.casefold()}
        if len(line) < 30 and not (named and len(named) > 1):
            continue
        words = terms(line)
        if len(words) < 4 and not named:
            continue
        hits = query & words
        # Favour explanatory prose over dates, section titles, and code.
        quality = (bool(re.search(r"[.!?。！？]$", line))
                   + bool(re.search(r"\b(is|are|has|provides?|uses?|allows?|can|because|means|when|by)\b", line, re.I))
                   - bool(re.search(r"[{}|]|\w+\(\)|\b\w+[A-Z]\w+[A-Z]", line)))
        # A question about a product is rarely answered by an old release date
        # or a list of unrelated products. Keep the definition and use cases.
        if hits and _DEFINITION.search(line):
            quality += 2
            if i < 6:
                quality += 2
        if not hits and not re.search(r"[.!?。！？]$", line):
            quality -= 2
        # A mechanism often spans several sentences. The later steps use
        # pronouns or name components instead of repeating the search terms.
        if how and hits and re.search(r"\b(works? (?:by|through)|mechanism|process (?:begins|starts))\b", line, re.I):
            quality += 10
            context_end = i + 6
        elif i <= context_end:
            quality += 8
        elif how and hits and re.search(r"\b(works?|because|due to)\b|^By [a-z]+ing\b", line, re.I):
            quality += 2
        if how and hits and re.search(r"\b(must|need to|have to|due to)\b", line, re.I):
            quality += 5
        if cost > 450:
            quality -= 3
        if not words or (not hits and not named and quality < 1):
            continue
        rows.append((i, line, cost, words, hits, named, quality))
    chosen, seen, covered = {}, set(), set()
    left = budget
    while rows:
        def score(row):
            i, _, cost, words, hits, named, quality = row
            novelty = len(words - seen) / len(words)
            adjacent = i - 1 in chosen or i + 1 in chosen
            return (len(named - covered), bool(hits or adjacent or quality >= 8),
                    len(hits - seen) + min(3, len(hits)) + quality + 2 * adjacent + novelty, -(cost // 120))
        best = max(rows, key=score)
        rows.remove(best)
        i, line, cost, words, _, named, _ = best
        if cost > left or (chosen and len(words - seen) < 2):
            continue
        left -= cost
        chosen[i] = line
        seen.update(words)
        covered.update(named)
        rows = [r for r in rows if r[2] <= left]
    if not chosen:
        return select_excerpt(topic, excerpt, budget - 2)
    result = ""
    last = -2
    for i, line in sorted(chosen.items()):
        if result:
            result += " " if last + 1 == i else " … "
        result += line
        last = i
    return result


def writer_cards(topic, cards, targets=()):
    """Preserve the original source IDs. Only these excerpts may support the draft."""
    if _size(list(cards.values())) <= PROMPT_BYTES:
        return cards
    pages = [i for i, card in cards.items() if card["kind"] == "page excerpt"]
    snippets = [i for i in cards if i not in pages]
    query = terms(topic) - _COMMON
    matches, overlap = {}, {}
    for i, c in cards.items():
        text = c["title"] + " " + c["excerpt"]
        # A page on A's pricing does not fill the pricing slot for B.
        matches[i] = {(s, f) for s, f in targets
                      if s.casefold() in text.casefold() and f.casefold() in c["excerpt"].casefold()}
        overlap[i] = len(terms(text) & query)

    order, sites, covered = [], set(), set()
    with_pages = bool(pages)
    for pool in (pages, snippets):
        while pool and len(order) < _MAX_PAGES:
            i = max(pool, key=lambda n: (
                len(matches[n] - covered), bool(overlap[n]), cards[n]["site"] not in sites, overlap[n]))
            pool.remove(i)
            # Snippets can fill an actual hole. Avoid crowding out stronger
            # page text with tangential hits from the same search.
            if pool is snippets and with_pages and len(order) >= 2 and not matches[i] - covered:
                break
            order.append(i)
            sites.add(cards[i]["site"])
            covered.update(matches[i])
    remaining = PROMPT_BYTES - 2
    result = {}
    order.sort(key=lambda i: _size(cards[i]))
    for pos, i in enumerate(order):
        record = {**cards[i], "title": cards[i]["title"][:74], "excerpt": ""}
        share = remaining // (len(order) - pos)
        room = share - _size(record) - 2
        record["excerpt"] = focus(topic, cards[i]["excerpt"], room, targets)
        if record["excerpt"]:
            remaining -= _size(record) + 1
            result[i] = record
    return {i: result[i] for i in cards if i in result}
