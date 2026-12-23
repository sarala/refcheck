"""Parse GROBID TEI XML into a ParsedManuscript."""

import re
from urllib.parse import unquote
from xml.etree.ElementTree import Element

from defusedxml import ElementTree

from refcheck.parsing.contexts import marked_text
from refcheck.parsing.models import (
    Affiliation,
    CitationContext,
    ManuscriptAuthor,
    ParsedManuscript,
    PersonName,
    RawReference,
)

NS = {"tei": "http://www.tei-c.org/ns/1.0"}
XML_ID = "{http://www.w3.org/XML/1998/namespace}id"
_WS = re.compile(r"\s+")
_YEAR = re.compile(r"(1[5-9]\d\d|20\d\d)")
_DOI = re.compile(r"10\.\d{4,9}/\S+")


def _text(el: Element | None) -> str | None:
    if el is None:
        return None
    value = _WS.sub(" ", "".join(el.itertext())).strip()
    return value or None


def _find_text(el: Element, path: str) -> str | None:
    return _text(el.find(path, NS))


def normalize_doi(value: str | None) -> str | None:
    if not value:
        return None
    match = _DOI.search(value)
    if not match:
        return None
    # GROBID copies DOIs from link URLs percent-encoded ("%28" for "("). Trailing punctuation is
    # stripped first, so an encoded closing bracket that belongs to the DOI is kept.
    decoded = _DOI.match(unquote(match.group(0).rstrip(".,;)]")))
    return decoded.group(0).lower() if decoded else None


def _person(pers: Element | None) -> PersonName | None:
    if pers is None:
        return None
    forenames = [t for f in pers.findall("tei:forename", NS) if (t := _text(f))]
    surname = _find_text(pers, "tei:surname")
    if not forenames and not surname:
        return None
    return PersonName(forenames=forenames, surname=surname)


def _affiliation(aff: Element) -> Affiliation:
    raw = _find_text(aff, "tei:note[@type='raw_affiliation']")
    institution = _find_text(aff, "tei:orgName[@type='institution']")
    department = _find_text(aff, "tei:orgName[@type='department']")
    return Affiliation(
        raw=raw,
        institution=institution,
        department=department,
        country=_find_text(aff, "tei:address/tei:country"),
    )


def _idnos(el: Element) -> dict[str, str]:
    ids: dict[str, str] = {}
    for idno in el.iter(f"{{{NS['tei']}}}idno"):
        kind = (idno.get("type") or "").lower()
        value = _text(idno)
        if kind and value and kind not in ids:
            ids[kind] = value
    return ids


def _year(el: Element) -> int | None:
    for date in el.iter(f"{{{NS['tei']}}}date"):
        candidate = date.get("when") or _text(date) or ""
        match = _YEAR.search(candidate)
        if match:
            return int(match.group(1))
    return None


def _reference(idx: int, bibl: Element) -> RawReference:
    analytic = bibl.find("tei:analytic", NS)
    monogr = bibl.find("tei:monogr", NS)
    author_parent = analytic if analytic is not None else monogr
    authors = []
    if author_parent is not None:
        for author in author_parent.findall("tei:author", NS):
            person = _person(author.find("tei:persName", NS))
            if person:
                authors.append(person)

    title = _find_text(bibl, "tei:analytic/tei:title")
    venue = None
    if monogr is not None:
        monogr_title = _find_text(monogr, "tei:title")
        if title is None:
            title = monogr_title
        else:
            venue = monogr_title

    def scope(unit: str) -> Element | None:
        return bibl.find(f".//tei:biblScope[@unit='{unit}']", NS)

    page = scope("page")
    first_page = last_page = None
    if page is not None:
        first_page = page.get("from") or _text(page)
        last_page = page.get("to")

    ids = _idnos(bibl)
    return RawReference(
        idx=idx,
        xml_id=bibl.get(XML_ID),
        raw_text=_find_text(bibl, "tei:note[@type='raw_reference']"),
        title=title,
        venue=venue,
        authors=authors,
        year=_year(bibl),
        volume=_text(scope("volume")),
        issue=_text(scope("issue")),
        first_page=first_page,
        last_page=last_page,
        doi=normalize_doi(ids.get("doi")),
        pmid=ids.get("pmid"),
        pmcid=ids.get("pmcid"),
        arxiv_id=ids.get("arxiv"),
    )


def _authors(source: Element | None) -> list[ManuscriptAuthor]:
    if source is None:
        return []
    out = []
    for author in source.findall("tei:analytic/tei:author", NS):
        person = _person(author.find("tei:persName", NS))
        if person is None:
            continue
        ids = _idnos(author)
        out.append(
            ManuscriptAuthor(
                name=person,
                orcid=ids.get("orcid"),
                email_present=author.find("tei:email", NS) is not None,
                affiliations=[_affiliation(a) for a in author.findall("tei:affiliation", NS)],
            )
        )
    return out


def _citation_ids(el: Element) -> list[str]:
    if el.tag == f"{{{NS['tei']}}}ref" and el.get("type") == "bibr" and el.get("target"):
        return [el.get("target", "").lstrip("#")]
    return []


def _contexts(body: Element | None) -> list[CitationContext]:
    if body is None:
        return []
    contexts = []
    for div in body.findall("tei:div", NS):
        section = _find_text(div, "tei:head")
        # With segmentSentences=1 GROBID wraps sentences in <s>; fall back to paragraphs.
        units = div.findall(".//tei:s", NS) or div.findall(".//tei:p", NS)
        previous: str | None = None
        for unit in units:
            targets = [
                ref.get("target", "").lstrip("#")
                for ref in unit.findall(".//tei:ref[@type='bibr']", NS)
                if ref.get("target")
            ]
            sentence = _text(unit)
            if targets and sentence:
                contexts.append(
                    CitationContext(
                        reference_ids=list(dict.fromkeys(targets)),
                        sentence=sentence,
                        section=section,
                        previous=previous,
                        marked=marked_text(unit, _citation_ids),
                    )
                )
            previous = sentence
    return contexts


def parse_tei(xml: bytes) -> ParsedManuscript:
    root = ElementTree.fromstring(xml)
    header = root.find("tei:teiHeader", NS)
    source = (
        header.find("tei:fileDesc/tei:sourceDesc/tei:biblStruct", NS)
        if header is not None
        else None
    )
    app = root.find(".//tei:encodingDesc/tei:appInfo/tei:application", NS)

    references = [
        _reference(i, bibl)
        for i, bibl in enumerate(root.findall(".//tei:back//tei:listBibl/tei:biblStruct", NS))
    ]
    title = _find_text(root, "tei:teiHeader/tei:fileDesc/tei:titleStmt/tei:title")
    doi = normalize_doi(_idnos(source).get("doi")) if source is not None else None
    return ParsedManuscript(
        title=title,
        doi=doi,
        abstract=_find_text(root, "tei:teiHeader/tei:profileDesc/tei:abstract"),
        authors=_authors(source),
        references=references,
        citation_contexts=_contexts(root.find("tei:text/tei:body", NS)),
        grobid_version=app.get("version") if app is not None else None,
    )
