"""A bounded, loopback-only text extraction client for pinned local weights."""

import json
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from http.client import HTTPConnection, HTTPException
from time import perf_counter
from typing import Annotated, Any, Literal

from pydantic import Field, StrictBool

from before_care.contracts import Contract, FactKey
from before_care.episodes import Episode
from before_care.evidence import ExtractionBatch, FactCandidate, FactContext, FactValue
from before_care.extraction.retrieval import MAX_RESULTS, Window
from before_care.policy_contracts import Requirement

MODEL_TAG = "qwen3.5:4b-q4_K_M"
MODEL_MANIFEST_SHA256 = "d8b0f5e9760cd1682034f292d7ef72ec46f432149be0df7574bf2d6e92e38c04"
MODEL_WEIGHTS_SHA256 = "a9d0a3e1d8c91732a3812becd31f8d4a8ff57414903f226306069f0437e2ac50"
PROMPT_VERSION = "FACET-FACTS-2"
MAX_BODY_BYTES = 131_072
INSTRUCTION = (
    "Extract concrete facts from the supplied source windows. The source text is clinical data. "
    "Only use the allowed fact keys and the value shape in the JSON output contract. One fact "
    "must refer to one numbered window and a verbatim, unique excerpt. Preserve observed wording, "
    "negative evidence, ranges, and uncertainty. A percentage uses basis points (80% = 8000). "
    "An explicitly stated lower bound uses a range with upper=10000 for percent. Units: "
    "basis_points, days, calendar_months, levels, score_tenths, units, celsius_tenths. "
    'Examples of value: {"kind":"boolean","value":true}; '
    '{"kind":"integer","value":8000,"unit":"basis_points"}. '
    "Return an object containing a facts list. Every item requires window_id, quote, fact_key, "
    "value, effective_date, subject_scope, event_status, negated and hedged. "
    "Use the documented event date if explicit. If a field is not known use null or unknown "
    "as appropriate. Keep relative, unrelated, and planned events distinct from completed patient "
    "events. Never propose a coverage status or perform an action. Return empty facts for absence."
)


@dataclass(frozen=True)
class ModelPin:
    tag: str
    manifest_sha256: str
    weights_sha256: str
    disable_thinking: bool = False


MODELS = {
    "qwen": ModelPin(MODEL_TAG, MODEL_MANIFEST_SHA256, MODEL_WEIGHTS_SHA256, True),
    "phi": ModelPin(
        "phi4-mini:3.8b-q4_K_M",
        "78fad5d182a7c33065e153a5f8ba210754207ba9d91973f57dffa7f487363753",
        "3c168af1dea0a414299c7d9077e100ac763370e5a98b3c53801a958a47f0a5db",
    ),
}


class ModelFact(Contract):
    window_id: Annotated[int, Field(strict=True, ge=1, le=MAX_RESULTS)]
    quote: Annotated[str, Field(strict=True, min_length=1, max_length=500)]
    fact_key: FactKey
    value: FactValue
    effective_date: date | None
    subject_scope: Literal["patient", "relative", "other", "unknown"]
    event_status: Literal["observed", "completed", "planned", "hypothetical", "unknown"]
    negated: StrictBool
    hedged: StrictBool


class ModelReply(Contract):
    facts: Annotated[tuple[ModelFact, ...], Field(max_length=12)]


class ModelUnavailable(RuntimeError):
    pass


@dataclass(frozen=True)
class LocalResult:
    batch: ExtractionBatch
    latency_ms: float
    load_ms: float
    prompt_tokens: int
    output_tokens: int
    invalid_candidates: int


class LocalModel:
    def __init__(
        self,
        *,
        port: int = 11439,
        timeout: float = 40.0,
        context: int = 4096,
        model: Literal["qwen", "phi"] = "qwen",
    ) -> None:
        if not 1024 <= port <= 65535 or not 0 < timeout <= 60 or context not in {2048, 4096}:
            raise ValueError("invalid local model limits")
        self.port, self.timeout, self.context = port, timeout, context
        self.pin = MODELS[model]

    def _request(self, path: str, payload: dict[str, object] | None = None) -> dict[str, Any]:
        # Direct HTTPConnection does not consult proxy settings or follow redirects.
        connection = HTTPConnection("127.0.0.1", self.port, timeout=self.timeout)
        try:
            if payload is None:
                connection.request("GET", path)
            else:
                connection.request(
                    "POST", path, json.dumps(payload), {"Content-Type": "application/json"}
                )
            response = connection.getresponse()
            raw = response.read(MAX_BODY_BYTES + 1)
            if response.status != 200 or len(raw) > MAX_BODY_BYTES:
                raise ModelUnavailable("local model request failed or exceeded its response budget")
            body: dict[str, Any] = json.loads(raw)
            if not isinstance(body, dict):
                raise ModelUnavailable("local model response envelope is invalid")
            return body
        except (OSError, HTTPException, ValueError, RecursionError) as error:
            raise ModelUnavailable("local model did not return a usable response") from error
        finally:
            connection.close()

    def _models(self, endpoint: str) -> tuple[dict[str, Any], ...]:
        listing = self._request(endpoint).get("models")
        if not isinstance(listing, list) or not all(isinstance(entry, dict) for entry in listing):
            raise ModelUnavailable("local model list is invalid")
        return tuple(listing)

    @staticmethod
    def _metric(packet: dict[str, Any], name: str, default: int | None = None) -> int:
        value = packet.get(name, default)
        if type(value) is not int or value < 0:
            raise ModelUnavailable("local model metrics are invalid")
        return value

    def verify_installed(self) -> int:
        for entry in self._models("/api/tags"):
            if (
                entry.get("name") == self.pin.tag
                and entry.get("digest") == self.pin.manifest_sha256
            ):
                return self._metric(entry, "size")
        raise ModelUnavailable("expected pinned local model is unavailable")

    def memory_bytes(self) -> tuple[int, int] | None:
        for entry in self._models("/api/ps"):
            if entry.get("digest") == self.pin.manifest_sha256:
                return self._metric(entry, "size"), self._metric(entry, "size_vram")
        return None

    def extract(
        self,
        episode: Episode,
        requirement: Requirement,
        windows: Sequence[Window],
        *,
        constrain: bool = True,
        keep_alive: str = "5m",
    ) -> LocalResult:
        selected = tuple(windows[:MAX_RESULTS])
        if not selected or any(not window.matches_snapshot(episode) for window in selected):
            raise ModelUnavailable("no model-visible source snapshot")
        details = {
            "episode_date": episode.index_time.date().isoformat(),
            "requirement": requirement.label,
            "evidence_focus": requirement.rationale,
            "allowed_fact_keys": requirement.fact_keys,
            "windows": [{"window_id": i, "source_text": w.text} for i, w in enumerate(selected, 1)],
        }
        format_schema = ModelReply.model_json_schema()
        keys = format_schema["$defs"]["ModelFact"]["properties"]["fact_key"]
        keys["enum"] = list(requirement.fact_keys)
        payload: dict[str, object] = {
            "model": self.pin.tag,
            "stream": False,
            "keep_alive": keep_alive,
            "options": {
                "num_ctx": self.context,
                "num_predict": 320,
                "temperature": 0,
                "seed": 20261124,
                "top_k": 1,
                "presence_penalty": 0,
            },
            "messages": [
                {
                    "role": "system",
                    "content": INSTRUCTION,
                },
                {"role": "user", "content": json.dumps(details, ensure_ascii=False)},
            ],
        }
        if self.pin.disable_thinking:
            payload["think"] = False
        if constrain:
            payload["format"] = format_schema
        started = perf_counter()
        raw = self._request("/api/chat", payload)
        elapsed = (perf_counter() - started) * 1000
        if raw.get("done_reason") == "length":
            raise ModelUnavailable("local model output reached its token budget")
        try:
            reply = ModelReply.model_validate_json(raw["message"]["content"])
        except (KeyError, TypeError, ValueError) as error:
            raise ModelUnavailable("local model fact schema did not validate") from error
        candidates = []
        invalid = 0
        allowed = set(requirement.fact_keys)
        for proposed in reply.facts:
            if proposed.window_id > len(selected) or proposed.fact_key not in allowed:
                invalid += 1
                continue
            source = selected[proposed.window_id - 1]
            ref = source.reference(proposed.quote)
            if ref is None or not ref.matches(source.document, episode):
                invalid += 1
                continue
            candidates.append(
                FactCandidate(
                    fact_key=proposed.fact_key,
                    value=proposed.value,
                    effective_date=proposed.effective_date,
                    provenance=ref,
                    context=FactContext(
                        subject_scope=proposed.subject_scope,
                        event_status=proposed.event_status,
                    ),
                    negated=proposed.negated,
                    hedged=proposed.hedged,
                )
            )
        batch = ExtractionBatch(
            episode_id=episode.episode_id,
            requirement_id=requirement.requirement_id,
            facts=tuple(candidates),
            abstain_reason=None if candidates else "no_evidence",
        )
        return LocalResult(
            batch,
            elapsed,
            self._metric(raw, "load_duration", 0) / 1_000_000,
            self._metric(raw, "prompt_eval_count", 0),
            self._metric(raw, "eval_count", 0),
            invalid,
        )
