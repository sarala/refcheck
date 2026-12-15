"""Person-name keys for matching authors across sources without identifiers."""

from refcheck.resolvers.normalize import fold


def _parts(text: str | None) -> list[str]:
    return fold(text).split() if text else []


def full_name_key(forename: str | None, surname: str | None) -> str | None:
    """`first-forename surname`, folded. None unless the forename is a full word."""
    first, last = _parts(forename), _parts(surname)
    if not first or not last or len(first[0]) < 2:
        return None
    return f"{first[0]} {''.join(last)}"


def initial_key(forename: str | None, surname: str | None) -> str | None:
    """`surname initial`, folded. Looser than the full-name key."""
    first, last = _parts(forename), _parts(surname)
    if not last:
        return None
    return f"{''.join(last)} {first[0][0]}" if first else "".join(last)


def split_display_name(name: str) -> tuple[str | None, str | None]:
    """Split "Andrew J Wakefield" into ("Andrew J", "Wakefield")."""
    words = name.strip().split()
    if not words:
        return None, None
    if len(words) == 1:
        return None, words[0]
    return " ".join(words[:-1]), words[-1]
