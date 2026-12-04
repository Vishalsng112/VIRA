"""Deterministic lexical ranking for knowledge results."""

from __future__ import annotations

import re

_TOKEN = re.compile(r"[a-z0-9]+")
_STOP = {
    "a", "an", "and", "are", "as", "at", "be", "by", "for", "from", "in",
    "is", "it", "of", "on", "or", "that", "the", "to", "was", "with",
}


def terms(text: str) -> set[str]:
    return {
        token
        for token in _TOKEN.findall((text or "").lower())
        if token not in _STOP and len(token) > 1
    }


def score(query: str, content: str) -> float:
    query_terms = terms(query)
    if not query_terms:
        return 0.0
    content_terms = terms(content)
    if not content_terms:
        return 0.0
    overlap = len(query_terms & content_terms)
    if overlap == 0:
        return 0.0
    coverage = overlap / len(query_terms)
    density = overlap / max(1, len(content_terms))
    return round(coverage + (density * 0.1), 6)
