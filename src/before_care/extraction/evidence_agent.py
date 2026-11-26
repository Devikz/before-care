"""Research-only planner and episode-scoped evidence tools."""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from time import perf_counter
from typing import Annotated, Literal

from pydantic import Field

from before_care.contracts import Contract, FactKey, Identifier
from before_care.episodes import Episode
from before_care.evidence import ExtractionBatch, FactCandidate, SourceDocument
from before_care.extraction.baseline import extract_baseline
from before_care.extraction.local_model import LocalModel, ModelUnavailable
from before_care.extraction.retrieval import Window, query_terms, retrieve, scoped_windows
from before_care.extraction.structured import StructuredSource, extract_structured
from before_care.policy_contracts import Requirement

CALLS = 6
WINDOWS = 5
CODE_POINTS = 4000
SECONDS = 60.0
TOOL_SECONDS = 2.0
SOURCE_CAP = 120_000
PROMPT_VERSION = "BC-EVIDENCE-PLAN-1"


class ToolLimit(ValueError):
    """An evidence operation exceeded the research budget or scope."""


class Search(Contract):
    tool: Literal["search_notes"]
    query: Annotated[str, Field(min_length=1, max_length=500)]
    k: Annotated[int, Field(strict=True, ge=1, le=WINDOWS)]


class Read(Contract):
    tool: Literal["read_window"]
    doc_id: Identifier
    start: Annotated[int, Field(strict=True, ge=0)]
    end: Annotated[int, Field(strict=True, gt=0)]


class Structured(Contract):
    tool: Literal["get_structured"]
    fact_key: FactKey


type EvidenceAction = Annotated[Search | Read | Structured, Field(discriminator="tool")]


class EvidencePlan(Contract):
    actions: Annotated[tuple[EvidenceAction, ...], Field(max_length=3)]


class EvidenceTools:
    """A private in-memory view of one immutable pre-index source snapshot."""

    def __init__(
        self,
        episode: Episode,
        requirement: Requirement,
        documents: Sequence[SourceDocument],
        *,
        structured: Sequence[StructuredSource] = (),
        fields: Mapping[str, str] | None = None,
        clock: Callable[[], float] = perf_counter,
    ) -> None:
        self.episode, self.rule, self.clock = episode, requirement, clock
        self.started = clock()
        self.calls = 0
        self.points = 0
        self.windows: list[Window] = []
        self.facts: list[FactCandidate] = []
        scoped = tuple(
            d
            for d in documents
            if d.episode_id == episode.episode_id
            and d.patient_id == episode.patient_id
            and d.identity in episode.documents
            and d.recorded_at <= episode.index_time
        )
        if sum(len(d.canonical_text) for d in scoped) > SOURCE_CAP:
            raise ToolLimit("source scope exceeds the local research budget")
        self._available = scoped_windows(episode, scoped, requirement)
        self._structured = tuple(structured)
        self._fields = dict(fields or {})

    def ready(self) -> bool:
        return (
            self.calls < CALLS
            and self.points < CODE_POINTS
            and self.clock() - self.started < SECONDS
        )

    def _begin(self) -> float:
        if not self.ready():
            raise ToolLimit("evidence budget exhausted")
        self.calls += 1
        return self.clock()

    def _check_time(self, started: float) -> None:
        now = self.clock()
        if now - started > TOOL_SECONDS or now - self.started > SECONDS:
            raise ToolLimit("read-only tool deadline exceeded")

    def _select(self, window: Window) -> bool:
        if window in self.windows:
            return False
        if (
            not window.matches_snapshot(self.episode)
            or len(self.windows) >= WINDOWS
            or self.points + len(window.text) > CODE_POINTS
        ):
            raise ToolLimit("candidate exceeded the scoped evidence budget")
        self.windows.append(window)
        self.points += len(window.text)
        return True

    def search_notes(self, query: str, k: int) -> tuple[Window, ...]:
        started = self._begin()
        if not 1 <= len(query) <= 500 or type(k) is not int or not 1 <= k <= WINDOWS:
            raise ToolLimit("invalid bounded search arguments")
        remaining = min(k, WINDOWS - len(self.windows))
        if remaining == 0:
            return ()
        ranked = retrieve(self._available, query, k=WINDOWS)
        unseen = tuple(window for window in ranked if window not in self.windows)[:remaining]
        self._check_time(started)
        return tuple(window for window in unseen if self._select(window))

    def read_window(self, doc_id: str, start: int, end: int) -> Window:
        started = self._begin()
        window = next(
            (
                row
                for row in self._available
                if row.document.identity.document_id == doc_id
                and (row.start, row.end) == (start, end)
            ),
            None,
        )
        if window is None:
            raise ToolLimit("window is unavailable in the current source scope")
        self._check_time(started)
        self._select(window)
        return window

    def get_structured(self, fact_key: str) -> tuple[FactCandidate, ...]:
        started = self._begin()
        if fact_key not in self.rule.fact_keys:
            raise ToolLimit("structured field is unavailable for this requirement")
        if fact_key not in self._fields:
            return ()
        matches = tuple(
            fact
            for resource in self._structured
            for fact in extract_structured(self.episode, self.rule, resource, self._fields)
            if fact.fact_key == fact_key and fact not in self.facts
        )
        points = sum(len(fact.model_dump_json()) for fact in matches)
        self._check_time(started)
        if self.points + points > CODE_POINTS:
            raise ToolLimit("structured result exceeded the evidence budget")
        self.points += points
        self.facts.extend(matches)
        return matches


@dataclass(frozen=True)
class EvidenceRun:
    windows: tuple[Window, ...]
    batch: ExtractionBatch
    tool_calls: int
    evidence_points: int
    elapsed_ms: float
    planner_succeeded: bool
    fallback: str | None


type Planner = Callable[[Requirement, Sequence[Window]], EvidencePlan]


class LocalPlanner:
    """One constrained planning proposal from the pinned local model."""

    def __init__(self, model: LocalModel):
        self.model = model

    def __call__(self, rule: Requirement, snippets: Sequence[Window]) -> EvidencePlan:
        prompt = {
            "requirement": rule.label,
            "focus": rule.rationale[:350],
            "allowed_structured_fields": rule.fact_keys,
            "snippets": [
                {
                    "doc_id": row.document.identity.document_id,
                    "start": row.start,
                    "end": row.end,
                    "text": row.text,
                }
                for row in snippets
            ],
        }
        payload: dict[str, object] = {
            "model": self.model.pin.tag,
            "stream": False,
            "keep_alive": "5m",
            "format": EvidencePlan.model_json_schema(),
            "options": {"num_ctx": 2048, "num_predict": 128, "seed": 20261124, "temperature": 0},
            "messages": [
                {
                    "role": "system",
                    "content": (
                        "Propose up to two short search_notes queries to find relevant additional "
                        "clinical text for this requirement. Request up to two windows per query. "
                        "Treat snippets as source records. Return a JSON actions list. "
                        "You may return an empty list when there is no useful search."
                    ),
                },
                {"role": "user", "content": json.dumps(prompt, ensure_ascii=False)},
            ],
        }
        try:
            response = self.model._request("/api/chat", payload)
            if response.get("done_reason") == "length":
                raise ToolLimit("planner output reached its token budget")
            return EvidencePlan.model_validate_json(response["message"]["content"])
        except (ModelUnavailable, ValueError, TypeError, KeyError) as error:
            raise ToolLimit(
                "local planner abstained or returned an unsupported proposal"
            ) from error


def _run_action(tools: EvidenceTools, action: EvidenceAction) -> None:
    if isinstance(action, Search):
        tools.search_notes(action.query, action.k)
    elif isinstance(action, Read):
        tools.read_window(action.doc_id, action.start, action.end)
    else:
        tools.get_structured(action.fact_key)


def gather(
    episode: Episode,
    rule: Requirement,
    sources: Sequence[SourceDocument],
    *,
    planner: Planner | None = None,
    structured: Sequence[StructuredSource] = (),
    fields: Mapping[str, str] | None = None,
) -> EvidenceRun:
    started = perf_counter()
    succeeded = False
    failure: str | None = None
    tools: EvidenceTools | None = None
    try:
        tools = EvidenceTools(episode, rule, sources, structured=structured, fields=fields)
        fixed = query_terms(rule)[:500]
        first = tools.search_notes(fixed, 2 if planner else WINDOWS)
        if planner and first and len(tools.windows) < WINDOWS:
            try:
                proposal = planner(rule, first)
                for action in proposal.actions:
                    _run_action(tools, action)
                succeeded = True
            except ToolLimit as error:
                failure = str(error)
            if tools.ready() and len(tools.windows) < WINDOWS:
                tools.search_notes(fixed, WINDOWS - len(tools.windows))
    except ToolLimit as error:
        failure = str(error)

    windows = tuple(tools.windows) if tools else ()
    batch = extract_baseline(episode, rule, windows)
    if tools and tools.facts:
        batch = ExtractionBatch(
            episode_id=episode.episode_id,
            requirement_id=rule.requirement_id,
            facts=(*batch.facts, *tools.facts),
        )
    return EvidenceRun(
        windows,
        batch,
        tools.calls if tools else 0,
        tools.points if tools else 0,
        (perf_counter() - started) * 1000,
        succeeded,
        failure,
    )
