"""Citation contexts: the sentences that cite a reference, with the citation marked."""

import re
from collections.abc import Callable
from xml.etree.ElementTree import Element

from refcheck.parsing.models import CitationContext, ParsedManuscript, RawReference

# Private-use characters, removed from the document's own text, so marks cannot be forged.
CITE_OPEN, CITE_SEP, CITE_CLOSE = "\ue000", "\ue001", "\ue002"
_MARKS = re.compile(f"[{CITE_OPEN}{CITE_SEP}{CITE_CLOSE}]")
_CITATION = re.compile(f"{CITE_OPEN}([^{CITE_SEP}]*){CITE_SEP}([^{CITE_CLOSE}]*){CITE_CLOSE}")
_WS = re.compile(r"\s+")

_ABBREVIATIONS = frozenset(
    {"al", "fig", "figs", "ref", "refs", "eq", "eqs", "e.g", "i.e", "cf", "vs", "dr", "mr", "mrs"}
    | {"prof", "no", "vol", "pp", "approx", "ca", "st", "resp", "inc", "sp", "spp", "sect", "etc"}
)
_CITE = f"{CITE_OPEN}[^{CITE_CLOSE}]*{CITE_CLOSE}"
# A sentence end may carry a superscript citation after the full stop ("... autism.14 Later").
_BOUNDARY = re.compile(
    rf"([.!?][\"'\u201d\u2019)\]]*(?:[\s,\u2013-]*{_CITE})*)\s+(?=[\"'\u201c(\[]?[A-Z0-9])"
)


def marked_text(el: Element, citation_ids: Callable[[Element], list[str]]) -> str:
    """Text of `el` with each citation element wrapped in citation marks."""

    def walk(node: Element) -> str:
        text = _MARKS.sub("", node.text or "")
        for child in node:
            text += walk(child) + _MARKS.sub("", child.tail or "")
        ids = citation_ids(node)
        if not ids:
            return text
        return f"{CITE_OPEN}{' '.join(ids)}{CITE_SEP}{_MARKS.sub('', text)}{CITE_CLOSE}"

    return _WS.sub(" ", walk(el)).strip()


def strip_marks(marked: str) -> str:
    return _CITATION.sub(lambda m: m.group(2), marked)


def cited_ids(marked: str) -> list[str]:
    ids = [i for m in _CITATION.finditer(marked) for i in m.group(1).split()]
    return list(dict.fromkeys(ids))


def mark_target(marked: str, ref_id: str) -> str:
    """Keep the marks around citations of `ref_id` only, without the ids."""

    def replace(m: re.Match[str]) -> str:
        inner = m.group(2)
        return f"{CITE_OPEN}{inner}{CITE_CLOSE}" if ref_id in m.group(1).split() else inner

    return _CITATION.sub(replace, marked)


def split_sentences(marked: str) -> list[str]:
    """Split a marked paragraph into sentences. Conservative: joins rather than over-splits."""
    out: list[str] = []
    start = 0
    for match in _BOUNDARY.finditer(marked):
        words = strip_marks(marked[start : match.start(1)]).split()
        last = words[-1].lower().lstrip("([\"'\u201c") if words else ""
        # "et al." and similar, single initials ("J. Smith").
        if match.group(1)[0] == "." and (last in _ABBREVIATIONS or len(last) == 1):
            continue
        out.append(marked[start : match.end(1)].strip())
        start = match.end()
    tail = marked[start:].strip()
    return [*out, tail] if tail else out


def paragraph_contexts(marked: str, section: str | None) -> list[CitationContext]:
    contexts = []
    previous: str | None = None
    for sentence in split_sentences(marked):
        plain = strip_marks(sentence)
        ids = cited_ids(sentence)
        if ids:
            contexts.append(
                CitationContext(
                    reference_ids=ids,
                    sentence=plain,
                    section=section,
                    previous=previous,
                    marked=sentence,
                )
            )
        previous = plain
    return contexts


def contexts_for(manuscript: ParsedManuscript, ref: RawReference) -> list[CitationContext]:
    if ref.xml_id is None:
        return []
    return [c for c in manuscript.citation_contexts if ref.xml_id in c.reference_ids]


def passage(context: CitationContext, ref_id: str) -> str:
    """Previous and citing sentence, with the citation of `ref_id` marked."""
    plain = _MARKS.sub("", context.sentence)
    sentence = mark_target(context.marked, ref_id) if context.marked else plain
    previous = _MARKS.sub("", context.previous or "")
    return f"{previous} {sentence}" if previous else sentence
