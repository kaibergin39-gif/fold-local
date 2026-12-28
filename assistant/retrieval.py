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


def follow_up(messages):
    """Resolve short follow-ups against the user's own previous topic, never model output."""
    latest = messages[-1].text.strip()
    if len(messages) >= 3 and len(latest) < 280 and re.search(
            r"\b(it|its|they|them|their|that|this|those|these|previous|more|he|she|his|her)\b"
            r"|^(and |what about |why\b|how so\b|go deeper\b|continue\b)", latest, re.I):
        previous = next((m.text for m in reversed(messages[:-1]) if m.role == "user"
                         and not m.text.startswith("Go deeper on the previous answer")), "")
        if latest.startswith("Go deeper on the previous answer"):
            return previous[:1200]
        return previous[:800] + " " + latest
    return latest[:1200]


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
            if index is None or index.include_memory != memory:
                # Exclude memories before tokenization and BM25 corpus statistics.
                index = Index(self.project, memory=memory)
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
_STYLE = re.compile(r"\b(tone|sign.off|writing|style|spelling|formal|informal|concise|brief|bullet[s]?|"
                    r"salutation|greetings?|date format|format|emails?|correspondence|language|voice)\b", re.I)
_MEMORY = re.compile(r"\b(?:remember about me|know about me|my (?:personal )?(?:memories|preferences)|personal memory)\b", re.I)
_IGNORE = set("my our your we you should would need want get make draft write email please project document "
              "documents files file across notes memory memories personal saved library remember know".split())


def missing_evidence(messages, memory: bool) -> str | None:
    """For an unanswered project lookup, avoid substituting a public namesake."""
    query = messages[-1].text.strip()
    if any(m.file for m in messages) or _WRITING.search(query):
        return None
    if not re.search(
            r"\b(project|documents?|files?|notes?|memories|memory|remember|our|my|about me)\b"
            r"|^(?:who (?:owns|runs|leads|manages|is responsible)|when (?:is|does|will)|whose )\b",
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
    owner = re.search(r"\b(?:owns|runs|leads|manages)\s+([\w-]+)", query, re.I)
    if owner and owner[1].casefold() in keys:
        anchors.add(owner[1].casefold())
    best = float(np.max(scores)) if scores is not None else 0
    threshold = max(.575, best - .06)
    ranked = []
    for i, p in enumerate(index.pages):
        memory = p.document in index.memory
        if personal and not memory:
            continue
        style = writing and memory and _STYLE.search(p.name + " " + p.excerpt)
        cosine = float(scores[i]) if scores is not None else 0
        semantic = cosine >= threshold and bool(keys)
        if i not in literal and not semantic and not style and i not in fallback and not recall:
            continue
        words = terms(p.name + " " + p.excerpt)
        overlap = keys & words
        if anchors and not anchors & words and not style:
            continue
        # A match for "team" alone is weak evidence for an email about a named launch.
        exact = i in literal and (bool(overlap) or not chat)
        if chat and writing and not overlap - {"team", "short", "update", "message", "reply"}:
            exact = False
        if exact or semantic:
            method = ("both" if semantic else "keyword") if exact else "semantic"
            score = cosine + (.13 / (1 + literal[i] * .18) if exact else 0)
            score += .15 * len(overlap) / max(1, len(keys))
        elif i in fallback or recall:
            method, score = "overview", 0
        elif style:
            method, score = "preference", 0
        else:
            continue
        if style and not overlap:
            method, score = "preference", .72
        ranked.append((score, i, method))
    primary, rest, seen = [], [], set()
    for _, i, method in sorted(ranked, key=lambda r: -r[0]):
        page = index.pages[i]
        (rest if page.document in seen else primary).append((page, method))
        seen.add(page.document)
    chosen = (primary + rest)[:limit]
    return Results([p for p, _ in chosen], [m for _, m in chosen], scores is not None)
