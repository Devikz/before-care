# Read-only evidence planning

The paired H4 experiment scored 24 synthetic requirements from the open validation split. Evidence recall changed by **+0.0 percentage points** with the local planner, 95% paired interval [+0.0, +0.0]. Median wall time was **7,382 times** that of fixed retrieval.

| Retrieval | Gold spans | Supported exact facts | Cases with supported candidates | p50 / p95 wall time |
| --- | ---: | ---: | ---: | ---: |
| Fixed BM25 | 23/23 | 11/23 | 13/24 | 0.92 ms / 1.57 ms |
| Phi planning with BM25 tools | 23/23 | 11/23 | 13/24 | 6768.03 ms / 9219.23 ms |

H4 missed the combined recall and latency gate. The workbench uses fixed retrieval.

The model returned an admissible plan in 24/24 cases. The incomplete-plan fallback was observed in 0 cases. Maximum usage was 5 tool calls, 2 windows and 166 evidence code points in a requirement. There were zero source scope violations and zero acknowledged facts across both arms. Deterministic unit controls covered time and call limits, a separate episode, a disallowed tool name and fallback. These controls do not estimate the probability of failures in other settings.

The Phi-4-mini Q4 planner used one strictly typed, local-only proposal within a 2,048-token context and a 128-token generation cap. Both arms shared the template extractor and contextual verifier. The tools work on one versioned snapshot, return bounded evidence, and expose no case write operations. The fixed arm ranks its first five scoped windows. The planner sees the first two and can propose focused scoped lookups before the same five-window limit.

The short validation records supplied at most two eligible windows per case. Fixed retrieval reached the recall ceiling on this set. These data cannot estimate gains on longer records. The samples were previously available for extractor validation. The final extraction holdout stayed unopened. The 10,000 case-cluster bootstrap draws describe the paired recall uncertainty. Running wall time reflects this warmed local setup on an Apple M4 with 16 GiB memory.

Raw results SHA-256 `a1f22b2b3efb7b55f75fdcff62c4ca6c9294094f733d9a29d24a9507b5a02189`. Study design SHA-256 `faa3f377d807d71618f61e6885b07de60533c411c5fdf2a3a8aca4f5e8497b1b`.

See the [design](agent-design.json) and [model setup](../docs/model-card.md). Run `make evidence-study EVIDENCE_STUDY_OUT=<fresh-local-directory>` with the pinned loopback model started and cloud mode disabled.
