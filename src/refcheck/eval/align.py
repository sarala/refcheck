"""Align a parsed reference list with the gold list (order-preserving)."""

from rapidfuzz import fuzz

from refcheck.parsing.models import RawReference
from refcheck.resolvers.normalize import fold

MIN_SIMILARITY = 0.5


def _key(ref: RawReference) -> str:
    return fold(ref.raw_text or " ".join(filter(None, [ref.title, ref.venue, str(ref.year or "")])))


def align(predicted: list[RawReference], gold: list[RawReference]) -> dict[int, int]:
    """Map predicted idx -> gold idx with a monotonic alignment maximizing text similarity.

    Needleman-Wunsch with zero gap cost; pairs below MIN_SIMILARITY are left unaligned.
    Handles references the parser dropped, split or merged.
    """
    p_keys, g_keys = [_key(r) for r in predicted], [_key(r) for r in gold]
    n, m = len(p_keys), len(g_keys)
    sim = [[fuzz.token_set_ratio(p, g) / 100 if p and g else 0.0 for g in g_keys] for p in p_keys]
    score = [[0.0] * (m + 1) for _ in range(n + 1)]
    for i in range(1, n + 1):
        for j in range(1, m + 1):
            pair = sim[i - 1][j - 1]
            take = score[i - 1][j - 1] + pair if pair >= MIN_SIMILARITY else float("-inf")
            score[i][j] = max(score[i - 1][j], score[i][j - 1], take)

    pairs: dict[int, int] = {}
    i, j = n, m
    while i > 0 and j > 0:
        pair = sim[i - 1][j - 1]
        if pair >= MIN_SIMILARITY and score[i][j] == score[i - 1][j - 1] + pair:
            pairs[predicted[i - 1].idx] = gold[j - 1].idx
            i, j = i - 1, j - 1
        elif score[i][j] == score[i - 1][j]:
            i -= 1
        else:
            j -= 1
    return pairs
