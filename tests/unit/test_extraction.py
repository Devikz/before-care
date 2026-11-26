from pathlib import Path

from before_care.evidence import IntegerValue, RangeValue, TextReference
from before_care.extraction.baseline import values_for_text
from before_care.extraction.benchmark import load_targets
from before_care.extraction.local_model import LocalModel, ModelUnavailable
from before_care.extraction.retrieval import query_terms, retrieve, scoped_windows
from before_care.extraction.service import extract_candidates
from before_care.extraction.structured import StructuredSource, canonical_hash, extract_structured

ROOT = Path(__file__).resolve().parents[2]


def test_retrieval_preserves_scoped_document_and_offsets() -> None:
    first, other = load_targets(ROOT / "evaluation/development")[:2]
    rule = first.requirement
    windows = scoped_windows(first.episode, [*other.documents, *first.documents], rule)
    ranked = retrieve(windows, query_terms(rule), k=3)
    assert ranked and all(item.document.patient_id == first.episode.patient_id for item in ranked)
    ref = ranked[0].reference("moderate axial lumbar pain")
    assert isinstance(ref, TextReference) and ref.matches(ranked[0].document, first.episode)
    assert not ref.matches(other.documents[0], first.episode)


def test_baseline_preserves_negative_values_ranges_and_scale_arithmetic() -> None:
    allowed = {"relief_bps"}
    values = list(values_for_text("Patient denies 80% relief and reports 40% relief.", allowed))
    assert [
        (value.value, negated) for _, value, negated, _ in values if isinstance(value, IntegerValue)
    ] == [(8000, True), (4000, False)]
    exact = next(iter(values_for_text("NRS 10 at baseline and 2 afterward.", allowed)))[1]
    assert exact == IntegerValue(kind="integer", value=8000, unit="basis_points")
    assert not list(values_for_text("NRS 0 at baseline and 0 afterward.", allowed))
    uncertain = next(iter(values_for_text("The range was 75% to 82% relief.", allowed)))[1]
    assert uncertain == RangeValue(kind="range", lower=7500, upper=8200, unit="basis_points")


def test_missing_local_model_falls_back_to_template(monkeypatch) -> None:
    first = load_targets(ROOT / "evaluation/development")[0]

    def unavailable() -> int:
        raise ModelUnavailable("test local model unavailable")

    model = LocalModel()
    monkeypatch.setattr(model, "verify_installed", unavailable)
    fallback = extract_candidates(first.episode, first.requirement, first.documents, model=model)
    direct = extract_candidates(first.episode, first.requirement, first.documents)
    assert fallback.mode == "template" and fallback.fallback_reason == "unavailable"
    assert fallback.batch == direct.batch and fallback.batch.facts


def test_structured_observation_carries_only_scoped_typed_evidence() -> None:
    first = load_targets(ROOT / "evaluation/development")[0]
    payload = {"entry": [{"field": {"kind": "boolean", "value": True}}]}
    source = StructuredSource.model_validate(
        {
            "identity": {
                "document_id": "SYN-RESOURCE",
                "version": 1,
                "sha256": canonical_hash(payload),
            },
            "episode_id": first.episode.episode_id,
            "patient_id": first.episode.patient_id,
            "recorded_at": first.episode.index_time,
            "payload": payload,
        }
    )
    scoped = first.episode.model_copy(update={"structured_sources": (source.identity,)})
    fields = {"functional_deficit_documented": "/entry/0/field"}
    extracted = extract_structured(scoped, first.requirement, source, fields)
    assert len(extracted) == 1 and extracted[0].provenance.kind == "structured"
    assert not extract_structured(first.episode, first.requirement, source, fields)
    source.payload["added"] = "modified after digest"
    assert not extract_structured(scoped, first.requirement, source, fields)


def test_model_contract_rejects_out_of_scope_windows_and_unknown_reply_fields(monkeypatch) -> None:
    import json

    import pytest

    first, other = load_targets(ROOT / "evaluation/development")[:2]
    model = LocalModel()
    foreign = scoped_windows(other.episode, other.documents, other.requirement)
    with pytest.raises(ModelUnavailable, match="snapshot"):
        model.extract(first.episode, first.requirement, foreign)

    def reply(path, payload):
        assert path == "/api/chat" and "format" in payload
        text = json.dumps({"facts": [], "review_status": "met"})
        return {"done_reason": "stop", "message": {"content": text}}

    monkeypatch.setattr(model, "_request", reply)
    windows = scoped_windows(first.episode, first.documents, first.requirement)
    with pytest.raises(ModelUnavailable, match="schema"):
        model.extract(first.episode, first.requirement, windows)


def test_model_requires_the_pinned_digest_and_valid_listing(monkeypatch) -> None:
    import pytest

    model = LocalModel()
    monkeypatch.setattr(
        model,
        "_request",
        lambda _path: {"models": [{"name": model.pin.tag, "digest": "0" * 64, "size": 10}]},
    )
    with pytest.raises(ModelUnavailable, match="expected pinned"):
        model.verify_installed()
    monkeypatch.setattr(model, "_request", lambda _path: {"models": [None]})
    with pytest.raises(ModelUnavailable, match="list is invalid"):
        model.verify_installed()


def test_model_rejects_over_budget_local_transport(monkeypatch) -> None:
    import pytest

    from before_care.extraction.local_model import MAX_BODY_BYTES

    class Response:
        status = 200

        def read(self, size):
            assert size == MAX_BODY_BYTES + 1
            return b" " * size

    class Connection:
        def __init__(self, address, _port, *, timeout):
            assert address == "127.0.0.1" and timeout > 0

        def request(self, method, _path):
            assert method == "GET"

        def getresponse(self):
            return Response()

        def close(self):
            pass

    monkeypatch.setattr("before_care.extraction.local_model.HTTPConnection", Connection)
    with pytest.raises(ModelUnavailable, match="response budget"):
        LocalModel().verify_installed()
