"""BM25 over explicitly scoped source text, preserving original code-point offsets."""

import re
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from math import log1p

from before_care.core.predicates import window_start
from before_care.episodes import Episode
from before_care.evidence import SourceDocument, TextReference, text_sha256
from before_care.policy_contracts import Requirement

TERMS = re.compile(r"[^\W_]+", re.UNICODE)
SENTENCE_BOUNDARY = re.compile(r"(?:[.!?](?=\s)|\n+)")
MAX_WINDOW = 500
MAX_RESULTS = 5


@dataclass(frozen=True)
class Window:
    document: SourceDocument
    start: int
    end: int
    text: str

    def matches_snapshot(self, episode: Episode) -> bool:
        return (
            self.document.identity in episode.documents
            and self.document.patient_id == episode.patient_id
            and self.document.episode_id == episode.episode_id
            and self.document.recorded_at <= episode.index_time
            and 0 <= self.start < self.end <= self.start + MAX_WINDOW
            and self.document.canonical_text[self.start : self.end] == self.text
        )

    def reference(self, quote: str) -> TextReference | None:
        offset = self.text.find(quote)
        if not quote or offset < 0 or self.text.find(quote, offset + 1) >= 0:
            return None
        start = self.start + offset
        return TextReference(
            kind="text",
            document=self.document.identity,
            char_start=start,
            char_end=start + len(quote),
            quote=quote,
            quote_sha256=text_sha256(quote),
        )


def _windows(document: SourceDocument) -> Iterable[Window]:
    text = document.canonical_text
    start = 0
    ends = [item.end() for item in SENTENCE_BOUNDARY.finditer(text)]
    if not ends or ends[-1] != len(text):
        ends.append(len(text))
    for end in ends:
        for window_start_offset in range(start, end, MAX_WINDOW):
            window_end = min(window_start_offset + MAX_WINDOW, end)
            content = text[window_start_offset:window_end]
            if content.strip():
                yield Window(document, window_start_offset, window_end, content)
        start = end


def scoped_windows(
    episode: Episode,
    documents: Sequence[SourceDocument],
    requirement: Requirement,
) -> tuple[Window, ...]:
    if requirement.lookback:
        anchor = (
            episode.index_time.date()
            if requirement.lookback.anchor == "index_date"
            else episode.request.intended_date
        )
        if anchor is None:
            return ()
        lower = window_start(anchor, requirement.lookback)
    else:
        lower = None
    by_identity = {
        doc.identity: doc
        for doc in documents
        if doc.patient_id == episode.patient_id
        and doc.episode_id == episode.episode_id
        and doc.recorded_at <= episode.index_time
        and (lower is None or doc.recorded_at.date() >= lower)
    }
    return tuple(
        window
        for identity in episode.documents
        if (doc := by_identity.get(identity)) is not None
        for window in _windows(doc)
    )


def query_terms(requirement: Requirement) -> str:
    return " ".join((requirement.label, requirement.rationale, *requirement.fact_keys))


def retrieve(windows: Sequence[Window], query: str, *, k: int = 5) -> tuple[Window, ...]:
    if not 1 <= k <= MAX_RESULTS:
        raise ValueError("retrieval limit must be from 1 through 5")
    if not windows:
        return ()
    query_tokens = set(TERMS.findall(query.casefold()))
    counters = [Counter(TERMS.findall(window.text.casefold())) for window in windows]
    lengths = [sum(items.values()) for items in counters]
    average = max(1.0, sum(lengths) / len(lengths))
    df = Counter(term for counts in counters for term in counts.keys() & query_tokens)
    scores = []
    for i, counts in enumerate(counters):
        norm = 1.2 * (0.25 + 0.75 * lengths[i] / average)
        score = sum(
            log1p((len(windows) - df[term] + 0.5) / (df[term] + 0.5))
            * counts[term]
            * 2.2
            / (counts[term] + norm)
            for term in sorted(counts.keys() & query_tokens)
        )
        scores.append(score)
    order = sorted(range(len(windows)), key=lambda index: (-scores[index], index))
    return tuple(windows[index] for index in order[:k])
