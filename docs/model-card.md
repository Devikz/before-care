# Local candidate extraction

Before Care's application default is deterministic template extraction and human review. Templates and open-weight models propose atomic evidence candidates. The extraction result excludes coverage status, action and acknowledgement fields. Model output is interpreted through the evidence contract. An unavailable model or an empty candidate batch returns template mode with the reason.

## Candidate provenance and runtime

| Candidate | Publisher license | Installed format | Registry manifest SHA-256 | Weights SHA-256 |
| --- | --- | --- | --- | --- |
| Qwen3.5-4B | Apache-2.0 | Ollama Q4_K_M `qwen3.5:4b-q4_K_M`, 3,324,173,934 bytes including projector and auxiliary blobs | `d8b0f5e9760cd1682034f292d7ef72ec46f432149be0df7574bf2d6e92e38c04` | `a9d0a3e1d8c91732a3812becd31f8d4a8ff57414903f226306069f0437e2ac50` |
| Phi-4-mini-instruct | MIT | Ollama Q4_K_M `phi4-mini:3.8b-q4_K_M`, 2,491,876,774 bytes including config and registry layers | `78fad5d182a7c33065e153a5f8ba210754207ba9d91973f57dffa7f487363753` | `3c168af1dea0a414299c7d9077e100ac763370e5a98b3c53801a958a47f0a5db` |

The publisher model cards are [Qwen3.5-4B](https://huggingface.co/Qwen/Qwen3.5-4B) and [Phi-4-mini-instruct](https://huggingface.co/microsoft/Phi-4-mini-instruct). The distributions are [Ollama Qwen Q4](https://ollama.com/library/qwen3.5%3A4b-q4_K_M) and [Ollama Phi Q4](https://ollama.com/library/phi4-mini/tags). Registry manifests were read and checked before downloading. Downloaded blobs were independently checked for length and SHA-256. Weights are ignored locally. The 8B-class shortlist model and Q8 repeats were omitted to preserve disk capacity on this host.

Development host is Apple M4, 16 GiB unified memory, macOS 26.6.2 arm64. Runtime is the installed Ollama 0.40.16 binary and its bundled llama-server, on `127.0.0.1:11439` with `OLLAMA_NO_CLOUD=1` and one concurrent request. The Ollama-launched Qwen runner used explicit `--offline` and the Metal backend. The adapter uses a direct loopback HTTP connection with no proxy or redirects. It checks the installed manifest digest. The model receives only pre-index synthetic source windows and an allowed fact-key list. Request-body debug logging stays disabled. [Ollama local mode](https://docs.ollama.com/faq#how-do-i-disable-ollamas-cloud-features) [Structured output API](https://docs.ollama.com/capabilities/structured-outputs)

## Reproduction

Use the pinned runtime, verified local model blobs and Python lock. Browser replay and template mode require no model runtime.

```sh
OLLAMA_HOST=127.0.0.1:11439 OLLAMA_MODELS="$PWD/models/ollama" \
  OLLAMA_NO_CLOUD=1 OLLAMA_NUM_PARALLEL=1 OLLAMA_MAX_LOADED_MODELS=1 ollama serve
```

In the repository terminal, select an unsealed split and an output directory excluded from distribution.

```sh
PYTHONPATH=src uv run --locked python scripts/compare_extraction.py \
  --split validation --model qwen --output artifacts/extraction/validation-qwen35-q4.json
PYTHONPATH=src uv run --locked python scripts/compare_extraction.py \
  --split validation --model phi --output artifacts/extraction/validation-phi4-q4.json
```

`--source-order`, `--unconstrained`, `--context 2048`, `--window-count 3` and `--cold` control comparison settings. The BC-013 report measures raw extractors. The status and safety comparison requires contextual verification and the locked review protocol. The model sees no reference answers. The private holdout is unavailable to the comparison CLI.

## Measured development and validation performance

All 24 validation requirements were attempted in each raw comparison. There were 23 reference facts. The initial shared baseline returned 25 candidates, 14 exact-value matches and fact F1 0.583. The final narrow percentage-context rule retained all 14 matches and removed two unsupported candidates on these same validation items. BM25 retrieved the full labeled span for 17 of 23 at rank one and 23 of 23 within three windows, with MRR 0.870. These notes are short and hand-authored.

| Mode | Candidates | Exact-value matches | Exact F1 | Span F1 | Output budget failures | Request latency p50 / p95 |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| Rules baseline, shared raw run | 25 | 14 | 0.583 | 0.583 | 0 of 24 | Local rules run without model IO |
| Qwen Q4, restricted JSON | 28 | 8 | 0.314 | 0.471 | 5 of 24 | 22.1 s / 36.6 s |
| Phi Q4, restricted JSON | 33 | 7 | 0.250 | 0.429 | 1 of 24 | 12.6 s / 21.8 s |

Both models used a 4,096-token runtime context, up to five retrieved windows, a 320-token output cap and the `FACET-FACTS-2` prompt. `/api/ps` reported up to 3,152,229,169 bytes of model memory for Qwen and 3,100,198,829 bytes for Phi. Sampled resident size of the task-owned runner was 3,487,696 KiB and 3,526,240 KiB, respectively. These separately observed memory measures are sampled, not system-wide maxima. For a cold Qwen development smoke request using the earlier prompt, wall time was 31.25 s with 7.65 s load. The first cold Phi validation call took 25.32 s with 6.07 s load. One cold sample per model does not estimate a cold p95. Exact support, false met, coverage and statuses require the contextual comparison.
