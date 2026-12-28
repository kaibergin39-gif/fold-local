"""Hybrid retrieval within one authorized project, with optional personal memory."""
import asyncio
import re
from dataclasses import dataclass
from itertools import groupby

import numpy as np
from fastapi import HTTPException

from . import embeddings, vector_cache
from .library import Index
from .passages import terms
from .vault import Passage, Project, Vault, find


@dataclass
class Results:
    passages: list[Passage]
    matches: list[str]
    semantic: bool

    def context(self, project: Project):
        kinds = {d.id: d.kind for d in project.items}
        return {"semantic": self.semantic, "matches": [
            {"name": p.name, "kind": kinds[p.document], "section": p.section,
             "excerpt": p.excerpt, "match": method}
            for p, method in zip(self.passages, self.matches, strict=True)]}


_LINKED = re.compile(
    r"\b(it|its|they|them|their|that|this|those|these|previous|more|he|she|his|her)\b"
    r"|^(and |what about |why\b|how so\b|go deeper\b|continue\b)", re.I)
_IDENT = re.compile(r"(?<!\w)([a-z]{1,12})[-_‐‑–—]?(\d{2,})(?!\w)", re.I)
_SPACED = re.compile(r"\b([a-z]{2,6}) +(\d{3,})\b", re.I)
_COMMON = set("in on at by to for and the from over due year may june july march april jan feb mar apr jun "
              "jul aug sep sept oct nov dec ticket issue case order id ref cost was with of or".split())


def identifiers(text: str) -> set[str]:
    """Preserve the complete ID, including leading zeroes, across separator variants."""
    return {prefix.casefold() + digits for pattern in (_IDENT, _SPACED)
            for prefix, digits in pattern.findall(text)
            if pattern is _IDENT or (prefix.casefold() not in _COMMON and
                                     (len(prefix) == 2 or prefix.isupper()))}


def follow_up(messages):
    """Keep the original user topic through a chain of short references."""
    history = []
    for msg in reversed(messages):
        if msg.role != "user":
            continue
        prompt = msg.text.strip()
        if prompt.startswith("Go deeper on the previous answer"):
            continue
        history.append(prompt)
        if (len(prompt) > 280 or len(history) >= 6 or not _LINKED.search(prompt)
                or identifiers(prompt) or re.match(r"^(?i:what about) [A-Z][a-z]+", prompt)):
            break
    query = " ".join(reversed(history)) if history else messages[-1].text
    return query if len(query) <= 1200 else query[:560] + " " + query[-639:]


class ProjectView:
    """Hold a snapshot across awaits. Reject old sessions and edited evidence."""
    def __init__(self, vault: Vault, pid: str, token: str | None):
        self.vault, self.token = vault, token
        self.generation = vault.generation
        # Only the internal scheduler can omit a token. HTTP passes "" when absent.
        data = vault.check(token) if token is not None else vault.data
        self.project = find(data.projects, pid)
        self._data = data

    def check(self):
        vault = self.vault
        data = vault.check(self.token, touch=False) if self.token is not None else vault.data
        if data is None or vault.generation != self.generation:
            raise HTTPException(401, "Unlock your vault to continue.")
        if data is not self._data:
            current = find(data.projects, self.project.id)
            if current.items != self.project.items:
                raise HTTPException(409, "Project sources changed. Ask again.")
            self._data = data

    async def _vectors(self, index: Index, query: str) -> np.ndarray:
        question = await asyncio.to_thread(embeddings.encode, [query], query=True)
        self.check()
        if index.vectors is None:
            blocks = []
            for doc, pages in groupby(index.pages, key=lambda p: p.document):
                inputs = [p.name[:120] + "\n" + p.excerpt for p in pages]
                rows = vector_cache.read(self.vault, doc, embeddings.MODEL_ID, inputs)
                if rows is None:
                    distinct = list(dict.fromkeys(inputs))
                    by_text = {}
                    for i in range(0, len(distinct), 12):
                        batch = distinct[i:i+12]
                        vectors = await asyncio.to_thread(embeddings.encode, batch)
                        self.check()
                        by_text.update(zip(batch, vectors, strict=True))
                    rows = np.stack([by_text[text] for text in inputs])
                    vector_cache.write(self.vault, doc, embeddings.MODEL_ID, inputs, rows)
                blocks.append(rows)
            index.vectors = np.concatenate(blocks)
        return index.vectors @ question[0]

    async def search(self, query: str, *, overview=False, chat=False, memory=True) -> Results:
        async with self.vault.retrieval_gate:
            self.check()
            pid = self.project.id
            index = self.vault.indexes.get(pid)
            # Reference-only notes are available only in the explicit Find passages view.
            reference = not (chat or overview)
            if index is None or index.include_memory != memory or index.include_reference != reference:
                # Exclude memories before tokenization and BM25 corpus statistics.
                index = Index(self.project, memory=memory, reference=reference)
                self.vault.indexes = {pid: index}
            if not index.pages or (chat and _GREETING.fullmatch(query.strip())):
                return Results([], [], embeddings.installed())
            scores = None
            if embeddings.installed():
                try:
                    scores = await self._vectors(index, query)
                except embeddings.EmbeddingUnavailable:
                    self.check()
            return rank(index, query, scores, overview=overview, chat=chat)


_GREETING = re.compile(r"(?:hi|hello|hey|good (?:morning|evening)|ok(?:ay)?|thanks?|thank you|bye)[!.?\s]*", re.I)
_WRITING = re.compile(r"\b(draft|write|rewrite|reply|compose|prepare|edit|polish|email|letter|message|memo)\b", re.I)
_DRAFT_FILLER = set("team short update message reply email draft announcement announcing letter "
                    "compose write prepare memo send note thanks thank please vendors".split())
# Take a named subject from common lower-case lookups too. Avoid treating
# general words as proper nouns merely because they are capitalized in a title.
_SUBJECT = re.compile(
    r"\b(?:owns|runs|leads|manages)\s+([\w-]+)"
    r"|\b(?:does|will|did)\s+([\w-]+)\s+(?:ship|launch|start|arrive|close|end|cost)\b"
    r"|\b(?:budget|cost|deadline|owner|release date|launch date) (?:of|for) ([\w-]+)\b", re.I)
_LEAVE = re.compile(r"\b(sick|medical|annual|parental|maternity|paternity|bereavement) (?:leave|days?)\b", re.I)
_MEMORY = re.compile(r"\b(?:remember about me|know about me|my (?:personal )?(?:memories|preferences)|personal memory)\b", re.I)
_IGNORE = set("my our your we you should would need want get make draft write email please project document "
              "documents files file across notes memory memories personal saved library remember know".split())


def clarify_ids(query: str, passages: list[Passage]) -> str | None:
    """Never infer an incomplete or ambiguous ticket number from nearby hits."""
    available = {i for p in passages for i in identifiers(p.name + " " + p.excerpt)}
    requested = identifiers(query)
    if requested and available and requested - available:
        return ("I could only find some of those IDs. Check the full identifiers or "
                "add the missing records before comparing them.")
    if not requested and (partial := re.search(r"\b(?:ticket|case|issue|order)\s*#?\s*(\d{2,})\b", query, re.I)):
        matches = [i for i in available if re.search(r"\d+$", i)[0] == partial[1]]
        if len(matches) > 1:
            return "Several records have that number. Which full ID, including its prefix, do you mean?"
        if not matches and available:
            return "I couldn’t find that number. Please check the complete ID, including its prefix."
    return None


def missing_evidence(messages, memory: bool) -> str | None:
    """For an unanswered project lookup, avoid substituting a public namesake."""
    query = messages[-1].text.strip()
    if not messages[-1].file and identifiers(query):
        return "I couldn’t find that exact ID in the selected sources. Check the prefix and number or add the record."
    if any(m.file for m in messages) or _WRITING.search(query):
        return None
    if not (identifiers(query) or _SUBJECT.search(query) or _LEAVE.search(query)) and not re.search(
            r"\b(project|documents?|files?|notes?|memories|memory|remember|our|my|about me)\b"
            r"|^(?:who (?:owns|runs|leads|manages|is responsible)|when (?:is|does|will)|whose)\b",
            query, re.I):
        return None
    if not memory:
        return ("I couldn’t find that in the project’s files or saved chats. Personal memory is off. "
                "You can enable it from the project menu if the answer is in a saved note.")
    return ("I couldn’t find that in this project’s files, saved chats or personal memory. "
            "Try a different name or add the relevant document to the project.")


def rank(index: Index, query: str, scores: np.ndarray | None, *, overview: bool, chat: bool) -> Results:
    """Blend literal BM25 rank with calibrated BGE cosine and preserve source diversity."""
    limit = 5 if chat else 7
    personal = bool(_MEMORY.search(query))
    writing = chat and bool(_WRITING.search(query))
    keys = terms(query) - _IGNORE
    recall = personal and not keys - {"preferences", "about", "anything", "everything"}
    lexical = index.search(query, limit=48)
    broad = index.search(query, limit=limit, overview=True) if overview and not lexical else []
    ids = {id(p): i for i, p in enumerate(index.pages)}
    literal = {ids[id(p)]: pos for pos, p in enumerate(lexical)}
    fallback = {ids[id(p)] for p in broad}
    # Avoid a plausible passage about another named entity, e.g. Atlas vs Polaris.
    anchors = {s.casefold() for s in re.findall(r"(?<!^)(?<=\s)[A-Z][\w-]{2,}\b", query)
               if s.casefold() in keys and s.casefold() not in {"english", "french", "british", "american"}}
    codes = identifiers(query)
    anchors.update(word.casefold() for match in _SUBJECT.findall(query) for word in match
                   if word and word.casefold() in keys)
    leave = _LEAVE.search(query)
    qualifiers = {leave[1].casefold()} if leave else set()
    if qualifiers & {"sick", "medical"}:
        qualifiers.update({"sick", "medical", "sickness", "illness"})
    if "annual" in qualifiers:
        qualifiers.update({"vacation", "holiday", "holidays"})
    best = float(np.max(scores)) if scores is not None else 0
    threshold = max(.575, best - .06)
    ranked = []
    for i, p in enumerate(index.pages):
        memory = p.document in index.memory
        if personal and not memory:
            continue
        style = writing and p.document in index.styles and p.section == 1
        source = p.name + " " + p.excerpt
        id_hit = bool(codes and codes.intersection(identifiers(source)))
        if codes and not id_hit:
            continue
        cosine = float(scores[i]) if scores is not None else 0
        semantic = cosine >= threshold and bool(keys)
        if not id_hit and i not in literal and not semantic and not style and i not in fallback and not recall:
            continue
        words = terms(source)
        overlap = keys & words
        if qualifiers and not (words & qualifiers):
            continue
        if not id_hit and anchors and not anchors & words and not style:
            continue
        # One shared noun can connect unrelated private matters. Drafts require
        # two independent topic words, an exact record ID or an explicit request
        # for the named memory. Writing preferences are opt-in at save time.
        if writing and memory and not style and not id_hit:
            topic_words = overlap - _DRAFT_FILLER
            named = (re.search(r"\b(memory|note|remember|memories)\b", query, re.I)
                     and bool(terms(p.name)) and terms(p.name) <= terms(query))
            if len(topic_words) < 2 and not named:
                continue
        # A match for "team" alone is weak evidence for an email about a named launch.
        exact = i in literal and (bool(overlap) or not chat)
        if chat and writing and not overlap - {"team", "short", "update", "message", "reply"}:
            exact = False
        if id_hit:
            method, score = "keyword", 2 + cosine
        elif exact or semantic:
            method = ("both" if semantic else "keyword") if exact else "semantic"
            score = cosine + (.13 / (1 + literal[i] * .18) if exact else 0)
            score += .15 * len(overlap) / max(1, len(keys))
        elif i in fallback or recall:
            method, score = "overview", 0
        elif style:
            method, score = "preference", 0
        else:
            continue
        if style:
            method, score = "preference", max(score, .84)
        ranked.append((score, i, method))
    primary, rest, seen = [], [], set()
    for _, i, method in sorted(ranked, key=lambda r: -r[0]):
        page = index.pages[i]
        (rest if page.document in seen else primary).append((page, method))
        seen.add(page.document)
    chosen = (primary + rest)[:limit]
    return Results([p for p, _ in chosen], [m for _, m in chosen], scores is not None)
