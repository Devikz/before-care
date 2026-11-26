# ADR-002 — Shared synthetic case and evidence contracts

Accepted November 24, 2026.

Pydantic is the authoritative runtime validator. Export its JSON Schema and generate TypeScript declarations from a single registry. The schema and declarations describe the transport shape. Cross-field, source-scope and integrity checks run on the Python boundary. Test both runtimes against one synthetic fixture.

Use half-open Unicode code-point offsets into canonical text. Normalize CRLF and CR to LF, preserve the original source text and retain a deterministic mapping to original code-point boundaries. Hash both source representations and every cited quote. Structured facts use a versioned resource identity, JSON Pointer and field-value digest. Untrusted candidate contracts have no verification or review fields.

Represent money and percentages as integer cents and basis points. Preserve measurement ranges and named units. The policy vocabulary is a typed, bounded tree of comparisons, grouped predicates, event counts and event intervals. Unregistered operations cannot enter the validated representation. Intended service-date policy windows are half-open. Document availability is evaluated against the snapshot cutoff separately.

Using UTF-16 offsets would tie the contracts to one runtime. Accepting free-form predicates or floating-point money would add cross-runtime ambiguity. Current contract tests and deterministic generation use existing local tools at $0 external spend. Semantic evidence verification, clinically independent review and complete FHIR validation have their own acceptance gates.
