"""Parse JATS XML (PMC / Europe PMC full text) into a ParsedManuscript.

Used as the answer key for GROBID: publisher XML has the reference list already
structured. Handles standard `element-citation` / `mixed-citation` markup and the
Europe PMC rendition, where a reference is a citation string plus `ext-link`
elements (DOI, PMID, PMCID and a Google Scholar link that carries the fields).
"""

import re
from urllib.parse import parse_qsl
from xml.etree.ElementTree import Element

from defusedxml import ElementTree

from refcheck.parsing.contexts import marked_text, paragraph_contexts
from refcheck.parsing.models import (
    Affiliation,
    CitationContext,
    ManuscriptAuthor,
    ParsedManuscript,
    PersonName,
    RawReference,
)
from refcheck.parsing.tei import normalize_doi

XLINK_HREF = "{http://www.w3.org/1999/xlink}href"
_WS = re.compile(r"\s+")
_YEAR = re.compile(r"(1[5-9]\d\d|20\d\d)")
_CITATION_TAGS = ("element-citation", "mixed-citation", "citation", "nlm-citation")


def _text(el: Element | None) -> str | None:
    if el is None:
        return None
    value = _WS.sub(" ", "".join(el.itertext())).strip()
    return value or None


def _year(value: str | None) -> int | None:
    match = _YEAR.search(value or "")
    return int(match.group(1)) if match else None


def _name(el: Element) -> PersonName | None:
    surname = _text(el.find("surname"))
    given = _text(el.find("given-names"))
    if el.tag == "string-name" and surname is None:
        surname = _text(el)
    if not surname:
        return None
    return PersonName(surname=surname, forenames=given.split() if given else [])


def _scholar_fields(citation: Element) -> dict[str, list[str]]:
    """Fields from Europe PMC's Google Scholar link (journal, title, author, volume...)."""
    for link in citation.findall("ext-link"):
        if link.get("ext-link-type") == "google-scholar":
            fields: dict[str, list[str]] = {}
            for key, value in parse_qsl(link.get(XLINK_HREF) or "", keep_blank_values=False):
                fields.setdefault(key, []).append(value.strip())
            return fields
    return {}


def _scholar_author(value: str) -> PersonName:
    # "A Ivanov", "BA Kaczkowska", "I. Oransky": initials first, surname last.
    parts = value.split()
    return PersonName(surname=parts[-1], forenames=[p.rstrip(".") for p in parts[:-1]])


def _ids(citation: Element) -> dict[str, str]:
    ids: dict[str, str] = {}
    for pub_id in citation.iter("pub-id"):
        kind, value = (pub_id.get("pub-id-type") or "").lower(), _text(pub_id)
        if kind and value:
            ids.setdefault(kind, value)
    for link in citation.findall("ext-link"):
        kind, value = (link.get("ext-link-type") or "").lower(), link.get(XLINK_HREF)
        if kind in ("doi", "pmid", "pmcid") and value:
            ids.setdefault(kind, value)
    return ids


_SKIP_IN_RAW = {"pub-id", "ext-link", "comment", "uri"}


def _join(a: str, b: str) -> str:
    # Adjacent elements with no separator ("Ivanov" + "A") get a space; punctuation does not.
    if a and b and a[-1].isalnum() and b[0].isalnum():
        return f"{a} {b}"
    return a + b


def _spaced_text(el: Element) -> str:
    """Element text as printed: "Ivanov A" rather than "IvanovA", identifiers left out."""
    text = el.text or ""
    for child in el:
        if child.tag not in _SKIP_IN_RAW:
            text = _join(text, _spaced_text(child))
        text = _join(text, child.tail or "")
    return text


def _raw_text(citation: Element) -> str | None:
    string = citation.find("named-content[@content-type='citation-string']")
    if string is not None:
        return _text(string)
    value = _WS.sub(" ", _spaced_text(citation)).strip()
    return value or None


def _reference(idx: int, ref: Element) -> RawReference | None:
    citation = next((c for tag in _CITATION_TAGS if (c := ref.find(tag)) is not None), None)
    if citation is None:
        return None
    scholar = _scholar_fields(citation)

    def first(tag: str, scholar_key: str | None = None) -> str | None:
        value = _text(citation.find(tag))
        if value is None and scholar_key and scholar.get(scholar_key):
            value = scholar[scholar_key][0]
        return value

    group = citation.find("person-group[@person-group-type='author']")
    if group is None:
        group = citation.find("person-group")
    names = [
        n
        for el in (group if group is not None else citation)
        if el.tag in ("name", "string-name") and (n := _name(el)) is not None
    ]
    if not names and group is not None:
        names = [PersonName(surname=c) for c in [_text(group.find("collab"))] if c]
    if not names:
        names = [_scholar_author(a) for a in scholar.get("author", []) if a.split()]

    title = first("article-title") or first("chapter-title")
    venue = first("source", "journal")
    if title is None and scholar.get("title"):
        title = scholar["title"][0]
    if title is None:
        # A book cited as a whole: its title is in <source>.
        title, venue = venue, None
    pages = scholar.get("pages", [""])[0].split("-")
    ids = _ids(citation)
    return RawReference(
        idx=idx,
        xml_id=ref.get("id"),
        raw_text=_raw_text(citation),
        title=title,
        venue=venue,
        authors=names,
        year=_year(first("year", "publication_year")),
        volume=first("volume", "volume"),
        issue=first("issue", "issue"),
        first_page=first("fpage") or first("elocation-id") or pages[0] or None,
        last_page=first("lpage") or (pages[1] if len(pages) > 1 and pages[1] else None),
        doi=normalize_doi(ids.get("doi")),
        pmid=ids.get("pmid"),
        pmcid=ids.get("pmcid") or ids.get("pmc"),
        arxiv_id=ids.get("arxiv"),
    )


def _author_contribs(meta: Element) -> list[Element]:
    contribs = []
    for group in meta.iter("contrib-group"):
        group_type = group.get("content-type")
        for contrib in group.findall("contrib"):
            kind = contrib.get("contrib-type") or group_type or "author"
            if kind == "author":
                contribs.append(contrib)
    return contribs


def _authors(meta: Element | None) -> list[ManuscriptAuthor]:
    if meta is None:
        return []
    affiliations = {
        aff.get("id"): Affiliation(raw=_text(aff)) for aff in meta.iter("aff") if aff.get("id")
    }
    authors = []
    for contrib in _author_contribs(meta):
        name_el = contrib.find("name")
        name = _name(name_el) if name_el is not None else None
        if name is None:
            continue
        orcid = _text(contrib.find("contrib-id[@contrib-id-type='orcid']"))
        affs = [
            affiliations[x.get("rid") or ""]
            for x in contrib.findall("xref[@ref-type='aff']")
            if (x.get("rid") or "") in affiliations
        ]
        authors.append(
            ManuscriptAuthor(
                name=name,
                orcid=orcid.rsplit("/", 1)[-1] if orcid else None,
                email_present=contrib.find(".//email") is not None,
                affiliations=affs,
            )
        )
    return authors


def _citation_ids(el: Element) -> list[str]:
    if el.tag == "xref" and el.get("ref-type") == "bibr":
        return (el.get("rid") or "").split()
    return []


def _contexts(root: Element) -> list[CitationContext]:
    body = root.find("body")
    if body is None:
        return []
    contexts: list[CitationContext] = []

    def walk(node: Element, section: str | None) -> None:
        for child in node:
            if child.tag == "sec":
                walk(child, _text(child.find("title")) or section)
            elif child.tag == "p":
                contexts.extend(paragraph_contexts(marked_text(child, _citation_ids), section))
            elif child.tag not in ("ref-list", "table-wrap", "fig"):
                walk(child, section)

    walk(body, None)
    return contexts


def parse_jats(xml: bytes) -> ParsedManuscript:
    root = ElementTree.fromstring(xml)
    meta = root.find("front/article-meta")
    doi = None
    if meta is not None:
        doi = normalize_doi(_text(meta.find("article-id[@pub-id-type='doi']")))
    # Europe PMC moves the reference list into the body, so search the whole document.
    refs = root.findall(".//ref-list/ref")
    references = [r for i, ref in enumerate(refs) if (r := _reference(i, ref)) is not None]
    # Keep idx contiguous even if a <ref> had no citation element.
    for i, ref_model in enumerate(references):
        ref_model.idx = i
    return ParsedManuscript(
        title=_text(meta.find("title-group/article-title")) if meta is not None else None,
        doi=doi,
        abstract=_text(meta.find("abstract")) if meta is not None else None,
        authors=_authors(meta),
        references=references,
        citation_contexts=_contexts(root),
    )
