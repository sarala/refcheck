"""Reference fixtures from the bibliography of PLOS ONE 10.1371/journal.pone.0217918 (CC BY 4.0).

Some fields are altered on purpose to exercise each resolution path.
"""

from refcheck.parsing.models import PersonName, RawReference


def _p(surname: str, *forenames: str) -> PersonName:
    return PersonName(surname=surname, forenames=list(forenames))


# Correct DOI: accepted after metadata agrees.
DOI_OK = RawReference(
    idx=0,
    title="Review and analysis of publication trends over three decades in three high impact "
    "medicine journals",
    venue="PLoS One",
    authors=[_p("Ivanov", "A")],
    year=2017,
    volume="12",
    first_page="e0170056",
    doi="10.1371/journal.pone.0170056",
    raw_text="Ivanov A, Kaczkowska BA, Khan SA, Ban J, Shoaib M. Review and analysis of "
    "publication trends over three decades in three high impact medicine journals. PLoS One. "
    "2017;12(1):e0170056.",
)

# No identifier, NLM abbreviated venue: found by search.
SEARCH_ABBREV = RawReference(
    idx=1,
    title="Why and how do journals retract articles? An analysis of Medline retractions 1988-2008",
    venue="J Med Ethics",
    authors=[_p("Wager", "E"), _p("Williams", "P")],
    year=2011,
    volume="37",
    first_page="567",
    raw_text="Wager E, Williams P. Why and how do journals retract articles? An analysis of "
    "Medline retractions 1988-2008. J Med Ethics. 2011;37(9):567-70.",
)

# DOI belongs to another paper: rejected, then resolved by search.
WRONG_DOI = RawReference(
    idx=2,
    title="Misconduct accounts for the majority of retracted scientific publications",
    venue="Proc Natl Acad Sci U S A",
    authors=[_p("Fang", "F", "C")],
    year=2012,
    volume="109",
    first_page="17028",
    doi="10.1136/jme.2010.040964",
    raw_text="Fang FC, Steen RG, Casadevall A. Misconduct accounts for the majority of retracted "
    "scientific publications. Proc Natl Acad Sci U S A. 2012;109(42):17028-33. "
    "doi:10.1136/jme.2010.040964",
)

# PMID only.
PMID_OK = RawReference(
    idx=3,
    title="Fraud: retracted articles are still being cited",
    venue="Nature",
    authors=[_p("Campanario", "J", "M")],
    year=2000,
    volume="408",
    first_page="288",
    pmid="11099018",
    raw_text="Campanario JM. Fraud: retracted articles are still being cited. Nature. "
    "2000;408(6810):288.",
)

# Grey literature (web page): no confident match.
GREY = RawReference(
    idx=4,
    title="Retraction Guidelines",
    authors=[_p("Wager", "E")],
    year=2009,
    raw_text="Wager E, Barbour V, Yentis S, Kleinert S, on behalf of COPE Council. Retraction "
    "Guidelines. Available from: https://publicationethics.org/files/retraction%20guidelines.pdf",
)

# The parser produced only the raw string.
RAW_ONLY = RawReference(
    idx=5,
    raw_text="Rosenkrantz AB. Retracted publications within radiology journals. "
    "AJR Am J Roentgenol. 2016;206(2):231-5.",
)

# Unregistered DOI and a typo in the title.
BAD_DOI_TYPO = RawReference(
    idx=6,
    title="Honorary authorship in radiologic research articles: assessment of frequncy and "
    "associated factors",
    venue="Radiology",
    authors=[_p("Eisenberg", "R", "L")],
    year=2011,
    volume="259",
    first_page="479",
    doi="10.9999/not.a.real.doi",
    raw_text="Eisenberg RL, Ngo L, Boiselle PM, Bankier AA. Honorary authorship in radiologic "
    "research articles: assessment of frequncy and associated factors. Radiology. "
    "2011;259(2):479-86.",
)

ALL = [DOI_OK, SEARCH_ABBREV, WRONG_DOI, PMID_OK, GREY, RAW_ONLY, BAD_DOI_TYPO]
