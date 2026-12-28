"""Extract untrusted text from a downloaded page without loading any subresources."""

import re
import warnings

from bs4 import BeautifulSoup, MarkupResemblesLocatorWarning, NavigableString, Tag, XMLParsedAsHTMLWarning


_SKIP = set("""
    script style noscript template iframe object canvas svg audio video
    nav footer aside form dialog button input textarea select
""".split())
_BLOCK = set("""
    address article blockquote br caption dd div dl dt figcaption figure h1 h2 h3 h4 h5 h6
    header hr li main ol p pre section table tr ul
""".split())
_HIDDEN_STYLE = re.compile(
    r"(?:^|;)\s*(?:display\s*:\s*none|visibility\s*:\s*(?:hidden|collapse)|"
    r"content-visibility\s*:\s*hidden|opacity\s*:\s*0(?:\.0+)?)\s*(?:!important\s*)?(?:;|$)",
    re.I,
)
_INVISIBLE = re.compile(r"[\x00-\x08\x0b-\x1f\x7f\u200b\u202a-\u202e\u2066-\u2069\ufeff]")
_WIKI_SKIP = set("""
    hatnote shortdescription mw-editsection mw-indicators mw-ref reference references
    mw-references-wrap reflist navbox vertical-navbox sidebar toc catlinks printfooter
    noprint sistersitebox infobox-caption mw-cite-backlink
""".split())
_WIKI_APPENDICES = set("""
    see_also notes explanatory_notes footnotes references citations notes_and_references
    references_and_notes further_reading external_links
""".split())
_EXPONENTS = str.maketrans("0123456789-−+", "⁰¹²³⁴⁵⁶⁷⁸⁹⁻⁻⁺")


def _skip(tag: Tag) -> bool:
    return (
        tag.name in _SKIP or tag.has_attr("hidden")
        or tag.get("aria-hidden", "").strip().lower() == "true"
        or tag.get("role", "").lower() in {"navigation", "contentinfo", "complementary", "dialog"}
        or bool({"hidden", "sr-only", "visually-hidden", "d-none"}.intersection(tag.get("class", [])))
        or bool(_HIDDEN_STYLE.search(tag.get("style", "")))
    )


def _bounded(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    prefix = text[:limit - 1]
    split = max(prefix.rfind(" "), prefix.rfind("\n"))
    return (prefix[:split] if split > 0 else prefix).rstrip() + "…"


def _paragraphs(fragments: list[str]) -> list[str]:
    return [" ".join(line.split()) for line in "".join(fragments).splitlines() if line.strip()]


def _wiki_appendix(heading: Tag) -> bool:
    # Older pages put the section identifier on a span inside the heading.
    anchor = heading.get("id")
    if not anchor:
        nested = heading.find("span", class_="mw-headline", recursive=False)
        anchor = nested.get("id") if nested else None
    return bool(anchor and anchor.casefold().replace(" ", "_") in _WIKI_APPENDICES)


def _article_body(sections: dict[str, list[str]], first_heading: int | None, main_articles: int) -> str:
    # Place the article lead before the infobox, preserving both the
    # author's overview and structured facts such as dates and locations.
    article = sections["wiki"]
    paragraphs = _paragraphs(article[:first_heading])
    facts = _paragraphs(sections["facts"])
    if facts:
        paragraphs.append("\n".join(facts))
    if first_heading is not None:
        paragraphs.extend(_paragraphs(article[first_heading:]))
    if not paragraphs:
        main = _paragraphs(sections["main"])
        primary = _paragraphs(sections["primary"])
        # A substantial nested article (e.g. a README) often starts below
        # tools and menus inside main. Keep the full main on listings.
        if main_articles == 1 and sum(map(len, primary)) >= max(300, sum(map(len, main)) // 2):
            paragraphs = primary
        else:
            paragraphs = main or _paragraphs(sections["article"]) or _paragraphs(sections["page"])
    return "\n\n".join(paragraphs)


def _html(text: str) -> tuple[str, str]:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", (MarkupResemblesLocatorWarning, XMLParsedAsHTMLWarning))
        soup = BeautifulSoup(text, "html.parser")
    title = description = ""

    # Traverse visible subtrees iteratively. A block boundary separates paragraphs
    # while inline tags preserve the document's own spaces and punctuation.
    sections = {name: [] for name in ("page", "main", "article", "primary", "heading", "wiki", "facts")}
    main_articles = 0
    appendix = False
    first_heading = None
    stack = [(soup, {"page"})]
    while stack:
        node, scopes = stack.pop()
        if isinstance(node, Tag):
            if _skip(node):
                continue
            if node.name == "title":
                title = title or node.get_text().strip()
                continue
            if node.name == "meta" and node.parent.name == "head":
                if (node.get("name", "").lower() == "description"
                        or node.get("property", "").lower() == "og:description"):
                    candidate = " ".join(node.get("content", "").split())
                    if len(description) < len(candidate) <= 1200:
                        description = candidate
                continue
            # Wikipedia's main region also contains hundreds of language
            # links, editing controls and other text outside the actual article.
            classes = node.get("class", [])
            if node.get("id") == "mw-content-text" or "mw-parser-output" in classes:
                scopes = {"wiki"}
                appendix = False
            if "wiki" in scopes or "facts" in scopes:
                if _WIKI_SKIP.intersection(classes) or node.get("typeof") == "mw:Extension/ref":
                    continue
                if node.name == "h2":
                    appendix = _wiki_appendix(node)
                    if first_heading is None:
                        first_heading = len(sections["wiki"])
                if "infobox" in classes or node.get("id") == "coordinates":
                    scopes = {"facts"}
            if scopes == {"page"} and (node.name == "header" or node.get("role") == "banner"):
                scopes = set()  # Keep a possible document heading, but skip site chrome.
            if node.name == "main" or node.get("role") == "main":
                scopes = scopes | {"main"}
            if node.name == "article" or node.get("role") == "article":
                if "main" in scopes:
                    if "primary" not in scopes:
                        main_articles += 1
                    scopes = scopes | {"primary"}
                else:
                    scopes = scopes | {"article"}
            if node.name == "h1" and not sections["heading"]:
                scopes = scopes | {"heading"}
            separator = "\n" if node.name in _BLOCK else " " if node.name in {"th", "td"} else ""
            if "facts" in scopes and separator and node.name != "tr":
                separator = " "  # Group each fact with its label, including nested divs.
            if separator:
                stack.append((separator, scopes))
            stack.extend((child, scopes) for child in reversed(node.contents))
            fragment = separator
        elif type(node) is NavigableString:  # Exclude comments and declarations.
            fragment = re.sub(r"\s+", " ", str(node))
            if node.parent.name == "sup" and re.fullmatch(r"[+−-]?\d+", fragment):
                fragment = fragment.translate(_EXPONENTS)  # 10 raised to 3 must not read as 103.
        elif type(node) is str:  # Closing block separator.
            fragment = node
        else:
            continue
        if fragment and not (appendix and "wiki" in scopes):
            for scope in scopes:
                sections[scope].append(fragment)

    body = _article_body(sections, first_heading, main_articles)
    # Video and JS-only pages sometimes expose only tab labels. Never
    # mistake their publisher's description for a transcript or article.
    if len(body) < 70 and len(description) >= 100 and not re.search(r"[\d.!?]", body):
        body = "Page description (metadata only)\n\n" + description
    return title or "".join(sections["heading"]), body


def extract_page(text: str, mime: str, *, limit: int = 8000) -> tuple[str, str]:
    """Return a short title and readable excerpt. Missing content is an empty string."""
    if type(limit) is not int or not 1 <= limit <= 120_000:
        raise ValueError("Invalid page text limit.")
    mime = mime.partition(";")[0].strip().lower()
    text = _INVISIBLE.sub("", text.replace("\r\n", "\n").replace("\r", "\n"))
    if mime in {"text/html", "application/xhtml+xml"}:
        title, body = _html(text)
    elif mime in {"text/plain", "text/markdown"}:
        title = ""
        lines = [" ".join(line.split()) for line in text.splitlines()]
        body = re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()
    else:
        return "", ""
    # HTML entities may have reintroduced invisible formatting characters.
    title = " ".join(_INVISIBLE.sub("", title).split())
    return _bounded(title, 200), _bounded(_INVISIBLE.sub("", body).strip(), limit)
