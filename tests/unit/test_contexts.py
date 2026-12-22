from refcheck.parsing.contexts import (
    CITE_CLOSE,
    CITE_OPEN,
    contexts_for,
    passage,
    split_sentences,
    strip_marks,
)
from refcheck.parsing.jats import parse_jats
from refcheck.parsing.models import CitationContext

JATS = b"""<article><front/><body><sec><title>Introduction</title>
<p>Vaccines are safe. A 1998 study claimed otherwise [<xref ref-type="bibr" rid="B1">1</xref>,
<xref ref-type="bibr" rid="B2">2</xref>]. Smith et al. (Fig. 2) disagreed.<xref ref-type="bibr"
rid="B2"><sup>2</sup></xref> Later work agreed.</p></sec></body>
<back><ref-list><ref id="B1"><mixed-citation>One</mixed-citation></ref>
<ref id="B2"><mixed-citation>Two</mixed-citation></ref></ref-list></back></article>"""


def test_jats_contexts_split_sentences_and_mark_the_target() -> None:
    manuscript = parse_jats(JATS)
    first, second = manuscript.citation_contexts
    assert first.reference_ids == ["B1", "B2"]
    assert first.section == "Introduction"
    assert first.sentence == "A 1998 study claimed otherwise [1, 2]."
    assert second.sentence == "Smith et al. (Fig. 2) disagreed.2"
    assert (
        passage(first, "B2")
        == f"Vaccines are safe. A 1998 study claimed otherwise [1, {CITE_OPEN}2{CITE_CLOSE}]."
    )
    assert len(contexts_for(manuscript, manuscript.references[1])) == 2


def test_document_text_cannot_forge_marks() -> None:
    context = CitationContext(
        reference_ids=["b0"],
        sentence=f"x {CITE_OPEN}y{CITE_CLOSE}",
        previous=f"{CITE_OPEN}z{CITE_CLOSE}",
    )
    assert passage(context, "b0") == "z x y"


def test_split_sentences_keeps_abbreviations_and_initials_together() -> None:
    text = "J. Smith vs. Jones, i.e. Both. Then it ended (twice). 3 followed"
    assert [strip_marks(s) for s in split_sentences(text)] == [
        "J. Smith vs. Jones, i.e. Both.",
        "Then it ended (twice).",
        "3 followed",
    ]
