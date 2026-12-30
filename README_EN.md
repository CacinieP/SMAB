# Small Model Agent Bench (SMAB)

> v0.2.0: `--repeats` aggregates repeated runs with mean, stddev and pass^k, and a new `smab probe` measures what the serving stack actually supports before you blame the model.
>
> [Chinese README](README.md)

[![License: Apache-2.0](https://img.shields.io/badge/License-Apache--2.0-blue.svg)](LICENSE)

An **executable** tool-calling benchmark for **0.3B–7B small models**. It does not stop at "is the JSON valid"; it measures *where capability starts to break as task entropy rises*.

The [Gemma 4 E4B / E2B evaluation record](docs/GEMMA4.md) documents fixed local serving conditions, raw repeated traces, core development trials and frozen-prompt confirmation results. It reports these separately from Kaggle and repository-repair performance.

The [E4B repository-repair comparison](docs/E4B_REPOSITORY_REPAIR.md) covers seven real Flask/pytest tasks under matched budgets: 1/7 passed before and after, with patches and independent grading evidence.

The [E4B thinking-switch comparison](docs/E4B_THINKING.md) keeps original prompt A and matched caps on three old tasks: off passed 1/3, on passed 0/3. It is a local development diagnostic; no LoRA was trained.

> Core hypothesis: the boundary is set jointly by **ambiguity × action space × task length × distribution shift**. Small models make excellent verifiable agent organs; whether they can own the whole control loop must be measured dimension by dimension, horizon by horizon.

## What is measured

| Dimension | Key question | Typical failure |
|---|---|---|
| relevance | Should a tool be called now? Ask when arguments are missing? | over-calling, guessing arguments |
| selection | Which of the similar tools? | weather forecast vs. climate normals |
| arguments | Argument extraction, types, normalization? | dates, negatives, ISO codes |
| planning | Call order and data dependencies? | next step before the ID exists |
| state tracking | Are tool return values actually used? | final answer drops the status code |
| recovery | Recover from timeout, empty result, sold out? | mechanical retry or giving up |
| stopping | Stop after success or unrecoverable error? | repeated sends, repeated refunds |

28 built-in bilingual episodes cover core/OOD splits, 0/1/2/3+ expected-call horizons, similar-tool distractors, parallel calls, missing-argument clarification, transient and terminal errors. All tools are simulated by local fixtures — running the benchmark produces **no real side effects**.

This is not a BFCL replacement. BFCL is the standardized function-calling leaderboard; SMAB targets small-model fine-tuning iteration: short editable cases, deterministic execution, dimension-level attribution, and first-class schema perturbation. The design references the [Berkeley Function Calling Leaderboard](https://github.com/ShishirPatil/gorilla/tree/main/berkeley-function-call-leaderboard) split of simple/multiple/parallel/relevance/multi-turn and format sensitivity.

## Quick start

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install -e '.[dev]'

# validate the dataset first
smab validate

# native function calling (vLLM, SGLang, llama.cpp, any compatible endpoint)
smab run \
  --model your-model \
  --base-url http://127.0.0.1:8000/v1 \
  --tool-format native \
  --output runs/your-model-native.json \
  --report runs/your-model-native.md
```

If the endpoint needs a key, it is read from `SMAB_API_KEY` by default; override with `--api-key-env`. Keys are never written into result files.

### Probe the serving stack first

The same weights can score very differently under different frameworks, chat templates, tool parsers and constrained-decoding backends. `smab probe` measures what an endpoint actually supports (12 checks: native tools, every `tool_choice` tier, multi-turn round-trip, parallel calls, `json_object`, and each structured-output dialect) and prints a recommended SMAB invocation:

```bash
smab probe --model your-model --base-url http://127.0.0.1:8000/v1 \
  --output runs/probe.json --report runs/probe.md
```

See [docs/FRAMEWORK_ADAPTATION.md](docs/FRAMEWORK_ADAPTATION.md) for the full methodology, controlled-experiment protocol, and authoritative references (vLLM, SGLang, llama.cpp docs; BFCL; τ-bench).

Recommended commands use checked protocol settings and never inject the probe's weather schema into a benchmark run. Dialect examples describe detected capabilities; benchmark JSON constraints must allow SMAB's `tool_calls` / `final` objects. Authentication, rate limits, service failures and inconclusive protocol checks require repair or a retry.

### Models without native function-calling tokens

`json` mode injects tool schemas into the system prompt and requires exactly one of:

```json
{"tool_calls":[{"name":"get_weather","arguments":{"city":"Shanghai","date":"2026-09-06"}}]}
```

```json
{"final":"Shanghai reached a high of 29°C today."}
```

If the server supports JSON Schema/grammar-constrained decoding, pass the matching sampling parameter via `--extra-body` so format capacity and semantic capacity can be observed separately.

For a plain chat endpoint that rejects `response_format`, use `--extra-body '{"response_format":null}'` to omit that field and rely on the system prompt for JSON output. This mode has no decoder constraint; inspect `protocol_error` results.

### Repeated runs and comparable conclusions (v0.2.0)

A single score is for debugging, not model selection. For the same model, protocol, schema and seed, run at least three times:

```bash
smab run \
  --model your-model \
  --base-url http://127.0.0.1:8000/v1 \
  --tool-format json \
  --schema-variant original \
  --temperature 0 \
  --repeats 3 \
  --output runs/your-model-json-r3.json \
  --report runs/your-model-json-r3.md
```

Repeat mode keeps every full trace and reports overall and perfect-case rate as mean ± stddev, plus **pass^k**. For each case with `c` full successes out of `n` repeats, compute `C(c,k) / C(n,k)`, then average over cases (`c < k` contributes zero). This is τ-bench's unbiased finite-sample estimator of succeeding in all k attempts; `pass^1` equals perfect-case rate, and k ranges up to the repeat count. Keep the seed fixed so variation is attributable to the model or server-side sampling, not schema randomization.

## Three controls you must run

```bash
smab run --model your-model --schema-variant original --output runs/original.json
smab run --model your-model --schema-variant shuffled --output runs/shuffled.json
smab run --model your-model --schema-variant aliased  --output runs/aliased.json
```

- `original`: original tool names and order;
- `shuffled`: deterministic shuffle of the tool list — position bias;
- `aliased`: tool names replaced by neutral `fn_01`-style names, descriptions kept — is the model reading semantics or memorizing names?

Also compare `native` vs `json`. If JSON constraints lift arguments but not relevance/recovery, the bottleneck is not syntactic.

## Run a single slice

```bash
# OOD recovery
smab run --model your-model --split ood --category recovery

# a single case, for fast regression during fine-tuning
smab run --model your-model --case-id recover_003

# repeated --category / --case-id take the union
smab run --model your-model --category relevance --category stopping
```

## How to read results

The JSON keeps full traces, tool outputs, stop reasons, endpoint usage and per-dimension scores; the Markdown report shows:

- overall and perfect-case rate;
- seven capability scores;
- core/OOD gap;
- scores by expected-call horizon 0/1/2/3+;
- lowest-scoring cases.

`overall` is the mean of the case's declared dimensions, 0–1. `success` is true only when every tested dimension is perfect, so it exposes single-point breaks in long chains far better than a lenient average.

**Strict task success.** Reports keep the `legacy-v0.2.0` dimension scores and perfect-case rate alongside `summary.strict.task_success_rate` (`strict-v1`). For `recover_001`, only a successful retry in a later turn after the timeout counts. Two requests in one turn or success followed by timeout can still earn legacy full credit, but both yield `score.strict.success=false`. Use `smab rescore <run-file>` to [compare both versions on public recordings](docs/STRICT_SCORING.md).

If per-step accuracy is `p`, the ceiling for a length-`h` trajectory is roughly `p^h`. Read `by_horizon`; do not compare single-step selection accuracy alone.

## Baselines (measured 2026-08-31)

The numbers below come from **28 episodes, temp=0 single pass, native channel**, 52 runs across AI Ping / ModelBest / OpenRouter (2026-08-31). `perfect` is the share of cases perfect on all tested dimensions — the same quantity as `success` in the result files.

| # | Model | Platform | overall | perfect | ¥/Mtok in/out | Mean latency |
|---|---|---|---|---|---|---|
| 1 | Qwen3.5-27B (2026) | AI Ping | **100.0%** | 100.0% | 0.6 / 4.8 | 9.0s |
| 2 | cohere/north-mini-code:free | OpenRouter | 99.6% | 96.4% | free | 5.5s |
| 3 | Qwen3.8-27B (2026) | AI Ping | 98.3% | 92.9% | 3 / 12 | 5.4s |
| 4 | Step-3.5-Flash (2026) | AI Ping | 97.3% | 92.9% | 0.7 / 2.1 | 4.2s |
| 5 | MiniCPM5-2B-0822 | ModelBest | 96.9% | 92.9% | ModelBest pricing | **1.9s** |
| 6 | Qwen3-30B-A3B | AI Ping | 96.7% | 89.3% | 0.75 / 3 | 2.3s |
| 7 | GLM-4.7-Flash / GLM-5.3-Flash | AI Ping | 95.6% | 85.7/82.1% | 0.5–1 / 1.5–3 | 2–18s |
| 8 | Qwen3.5-Flash (2026) | AI Ping | 95.2% | 92.9% | 0.2 / 2 | 3.3s |
| 9 | Qwen3-Coder-30B-A3B | AI Ping | 95.1% | 89.3% | 0.7–1 / 2.8–4 | 4.4s |
| 10 | Qwen3-VL-30B-A3B-Thinking | AI Ping | 94.3% | 89.3% | 0.75 / 2.8–7.5 | 11.1s |
| 11 | Qwen3-30B-A3B-Instruct-2507 | AI Ping | 92.9% | 85.7% | 0.75 / 3 | 1.9s |
| 12 | Qwen2.5-14B-Instruct | AI Ping | 91.3% | 75.0% | 0.99 / 0.99 | 4.2s |
| 13 | Qwen3.5-9B (2026) | AI Ping | 90.5% | 82.1% | 0.5 / 4 | 3.3s |
| 14 | Qwen3-8B | AI Ping | 90.2% | 82.1% | 0–0.5 / 0–2 | 2.9s |
| 15 | GLM-4-9B-0414 (free) | AI Ping | 88.3% | 71.4% | free | 1.9s |
| 16 | Qwen3-14B | AI Ping | 87.8% | 71.4% | 0.5–5 / 1.6–5 | 11.2s |
| 17 | Qwen3.5-4B (free, 2026) | AI Ping | 85.1% | 71.4% | free | 8.1s |
| 18 | Qwen3-4B (free) | AI Ping | 82.2% | 67.9% | free | 5.6s |
| 19 | Qwen2.5-7B-Instruct | AI Ping | 60.2% | 35.7% | 0.35 / 0.35 | 6.9s |

Nine additional free OpenRouter small models were measured (native): nemotron-3.5-lightning 94.4% and ling-3.0-flash-fin 92.0% are usable; most free entries collapse under the `json` protocol (26.9–30.1%) and only work on the native FC path. Runs marked `err` (rate-limit interruptions) are slightly underestimated.

Three readings:

- **Generation beats parameter count**: a 2026 2B (MiniCPM5-2B, 96.9%) beats a 2024 7B (Qwen2.5-7B, 60.2%) by **36.7pp**. Select by training generation first, parameter scale second.
- **The protocol channel is an independent variable**: Qwen3-4B native 82.2% → json 90.5% (+8.3pp, JSON constraints rescue argument extraction); MiniCPM5-2B native 96.9% → json 83.1% (native stronger). The same model can differ by ten to fifty points across channels — any comparison must state the protocol.
- **recovery is the universal weak spot**: recovery trails other dimensions by 10–30pp across the table; the h3+ horizon segment shows cliffs (e.g. Qwen3.5-9B h2 92.4% → h3+ 43.8%).

> The numbers above are single-pass temp=0 observations; for production usability measure pass^k with `--repeats`.

## Local on-device batch (2026-11-06, models up to 3B)

These runs used local llama.cpp or MNN runtimes on 28 core episodes at temperature 0. The columns give overall scores (%) for prompt-only JSON (A), JSON with constrained decoding (B), and native tool calls (C). Within a cell, scores follow the order of precisions in the second column. [Run commands and saved traces](docs/evidence/local-edge-2026-11-06/).

| Model | Precision | A: JSON | B: constrained JSON | C: native |
|---|---|---:|---:|---:|
| Qwen3.5-2B | Q8_0 / BF16 | 74.4 / 72.6 | 77.0 / 75.8 | 89.9 / 89.9 |
| MiniCPM5-2B | Q8_0 / F16 | 44.5 / 43.7 | 78.9 / 80.3 | **94.6** / **96.7** |
| LFM2.5-2.6B | Q8_0 / F16 | 29.3 / 29.3 | 29.3 / 29.3 | 91.6 / 93.5 |
| LFM2.5-1.2B-Instruct | Q8_0 / F16 | 37.3 / 37.3 | 39.9 / 39.9 | 81.0 / 81.2 |
| MiniCPM5-1B | Q8_0 / F16 | 35.3 / 35.8 | 34.7 / 36.2 | 83.8 / 84.7 |
| Qwen3.5-0.8B | Q8_0 / BF16 | 32.5 / 31.0 | 29.7 / 29.7 | 83.8 / 81.5 |
| LFM2.5-350M | Q8_0 / F16 | 30.3 / 29.9 | 43.1 / 41.5 | 72.6 / 73.5 |
| LFM2.5-230M | Q8_0 / F16 | 29.3 / 29.3 | 33.5 / 38.9 | 65.9 / 70.0 |
| MNN-Pocket-0.3B (MNN INT4 / GGUF Q8 / F16) | INT4 / Q8 / F16 | 29.2 / 30.1 / 30.4 | unsupported / 28.1 / 28.4 | unsupported |
| MiniCPM-V-4.7-1B (October baseline) | Q8_0 / F16 | 35.8 / 35.1 | 40.9 / 40.9 | 86.4 / 83.8 |

Tool-call format had a larger effect than precision in these runs. At Q8_0, LFM2.5-2.6B scored 29.3% with prompt-only JSON and 91.6% with native tool calls. On prompt-only JSON, Qwen3.5-2B scored 74.4% and MiniCPM5-2B scored 44.5%. MiniCPM5-2B led the native column at both tested precisions. Across paired Q8_0 and F16/BF16 runs, the scores differed by at most five percentage points, usually by two or less. MNN-Pocket-0.3B had no native parser in the tested setup and scored about 29–30% with prompt-only JSON. These results favor testing the intended tool-call format before choosing a precision for deployment.

## Local on-device batch (2026-11-16, two MiniCPM models at F16, repeats=3)

> Same scope as the local batches (llama.cpp on-device, **not** the API leaderboard), with three differences: llama.cpp **1.0.0 stable**, **`--repeats 3`** (mean ± stddev + pass^k — the first local batch to land the repo's v0.2.0 protocol), plus the 13-episode extra regression set and on-device throughput. Hardware: M5 Max / 64 GB. Evidence in [`docs/evidence/minicpm-local-r3-2026-11-16/`](docs/evidence/minicpm-local-r3-2026-11-16/).

| Model | Channel | core (28) | extra (13) | Throughput |
|---|---|---|---|---|
| MiniCPM5-2B | native | **96.1% ± 0.8** | **97.6% ± 0.0** | ≈87 tok/s |
| MiniCPM5-2B | json | 87.3% ± 0.3 | 95.3% ± 0.0 | ≈87 tok/s |
| MiniCPM-V-4.7-1B | native | 85.8% ± 0.0 | 89.2% ± 0.0 | ≈161 tok/s |
| MiniCPM-V-4.7-1B | json | 40.9% ± 0.0 | 58.6% ± 0.0 | ≈161 tok/s |

Readings:

- **MiniCPM5-2B has no weak dimension on native** (lowest selection 93.4%; recovery/planning/relevance at 100), cross-checked against the 11-06 batch's F16 single pass (96.7). The json channel loses state_tracking (46.7%) and the 3+ horizon segment (48.3%).
- **MiniCPM-V-4.7-1B breaks on native relevance (50%) / recovery (62.5%)**: it over-calls when it should clarify or answer directly, and adjusts poorly after recoverable errors. Its json channel collapses (core 40.9%, identical to the 11-06 B channel) — the model was not trained for SMAB's json protocol, so that number reflects protocol fit, not capability.
- **First repeats=3 + pass^k local batch**: at temp 0 the three passes are nearly identical (std ≤0.8pp) and pass³ equals the perfect-case rate (2B native 85.7%, 1B native 75.0%) — local F16 inference is highly deterministic under this protocol.

## Same-base-model, two post-training routes (2026-11-16, Sage-A1.5 vs MiniCPM-V 4.7 35B-A3B, Q4_K_M)

> These two checkpoints share the **architecture (`qwen35moe`)**, the **base model (Qwen3.6-35B-A3B)**, the **quantisation (Q4_K_M)** and the **runtime** (llama.cpp 1.0.0 on an M5 Max / 64 GB, loaded serially), so the remaining difference is essentially post-training and tool-protocol adaptation. Protocol: 28 + 13 episodes, temp=0, seed=0, `--repeats 3`, schema `original`, text-only (neither side mounts mmproj), and **neither vendor's recommended sampling is loaded**. Evidence in [`docs/evidence/sage-vs-minicpm-2026-11-16/`](docs/evidence/sage-vs-minicpm-2026-11-16/).

| Model | Channel | core (28) | extra (13) | Throughput |
|---|---|---|---|---|
| Sage-A1.5 (as shipped, thinking on) | native | **98.6% ± 0.0** (perfect 96.4%) | 90.8% ± 0.0 (69.2%) | ≈116 tok/s |
| Sage-A1.5 (as shipped, thinking on) | json | **96.7% ± 0.1** (89.3%) | **96.1% ± 0.0** (84.6%) | ≈107 tok/s |
| Sage-A1.5 (`enable_thinking:false`) | native | 88.9% ± 0.0 (85.7%) | 81.4% ± 0.0 (69.2%) | ≈107 tok/s |
| Sage-A1.5 (`enable_thinking:false`) | json | 95.1% ± 0.4 (92.9%) | 83.4% ± 1.1 (59.0%) | ≈89 tok/s |
| MiniCPM-V 4.7 35B-A3B | native | 95.6% ± 0.0 (89.3%) | **91.7% ± 0.0** (69.2%) | ≈104 tok/s |
| MiniCPM-V 4.7 35B-A3B | json | 91.3% ± 0.0 (82.1%) | 82.0% ± 0.0 (69.2%) | ≈91 tok/s |

Readings:

- **Sage-A1.5 tops core, and its edge is "should I act at all"**: relevance 100% (MiniCPM 83.3%), state_tracking 100% (93.3%), stopping 98.8% (96.4%); case-wise it only loses `sel_001`, the similar-tool confusion episode.
- **On the extra regression set MiniCPM is slightly ahead and about twice as cheap**: 91.7% vs 90.8%, `stopping` at 100%, and 44% of the counterpart's completion tokens. All three configurations report the same 69.2% perfect-case rate, but **the failing cases are not the same set**; `m47_arg_101` (exact ISO timestamp) and `m47_stop_101` (single-shot side effect + ID echo) are failed by **every** configuration.
- **The thinking switch is a strong independent variable, not a fairness control**: injecting `chat_template_kwargs:{"enable_thinking":false}` into Sage costs 9.7pp on core×native, drops relevance 100%→66.7%, produces 12 `max_turns` aborts out of 84 runs (tool-call churn) and inflates prompt tokens from 93,330 to 148,851. MiniCPM's GGUF template states `thinking hard-disabled for llama`, i.e. it has no comparable switch — so "disable thinking on both sides" is not the fair reading; the main table uses each model's shipped default.
- **`max_tokens` is not the bottleneck for tool turns**: the 512 and 2048 passes score identically (98.6% / 96.4%), with thinking averaging ~280 tokens; the budget only becomes a problem on open-ended questions, where thinking can consume the whole completion and leave `content` empty.

## Datasets and extension

- [`datasets/tools.json`](datasets/tools.json): tool catalog with JSON Schemas;
- [`datasets/core.jsonl`](datasets/core.jsonl): 28 executable episodes (default);
- [`datasets/minicpm47_extra.jsonl`](datasets/minicpm47_extra.jsonl): 13 additional regression episodes (missing-argument clarification, 12h→24h normalization, h3 dependency chains, terminal-error no-retry, single-shot side effects), select with `--dataset datasets/minicpm47_extra.jsonl`;
- [`docs/DATASET_FORMAT.md`](docs/DATASET_FORMAT.md): case, fixture, oracle and scoring fields;
- [`docs/EVALUATION_PROTOCOL.md`](docs/EVALUATION_PROTOCOL.md): recommended experiment matrix and reporting rules;
- [`docs/BENCHMARK_METHODOLOGY_ZH.md`](docs/BENCHMARK_METHODOLOGY_ZH.md): full methodology (Chinese);
- [`docs/FRAMEWORK_ADAPTATION.md`](docs/FRAMEWORK_ADAPTATION.md): inference-framework adaptation evaluation;
- [`SMALL_MODELS.md`](SMALL_MODELS.md): pending small-model candidate names.

Add your own domain tools to the catalog, then express deterministic returns, transient errors, empty results or permission errors with fixtures. Never put live tokens, customer data or real side effects into the benchmark.

## Development

```bash
python -m pip install -e '.[dev]'
pytest
smab validate
```

The project itself does not depend on the OpenAI Python SDK; the runtime only uses the standard library to call OpenAI-compatible `/chat/completions`, which keeps it easy to embed in local fine-tuning and inference images.

## Scope boundaries

SMAB currently targets the deterministic tool-use control loop. It does not measure open web-search quality, long-term memory, visual tools or factual coverage, and it never hands the model's natural language to another LLM judge. Final answers are scored only by explicit key-fact checks, so a judge model cannot mask real changes in a small model.

## License

Source code, documentation and the built-in benchmark datasets are licensed under [Apache License 2.0](LICENSE), with attribution in [NOTICE](NOTICE). Unless stated otherwise, contributions are provided under the same license.

[`SMALL_MODELS.md`](SMALL_MODELS.md) only lists third-party model identifiers. This repository does not distribute those models' weights, code, training data or services; using third-party models is subject to their respective licenses and terms.

## Kaggle metrics and reproducibility

The [public Kaggle leaderboard](https://www.kaggle.com/benchmarks/cacinie/smab-small-model-agent-bench/leaderboard) uses a separate `kbench-native` channel. Its v1 `smab_overall` means **perfect-case rate**, not this repository's partial-credit `overall`. The platform composite is another metric. Eight tasks mean seven dimensions plus perfect-case rate over 28 episodes.

See [docs/KAGGLE.md](docs/KAGGLE.md) for the dated snapshot, protocol differences, confirmed HTTP 429 failure, and self-contained notebook export. The new `kbench-native-v2` reuses repository scoring and preserves repeated traces, standard deviations and pass^k. A live 28-episode Gemini 3.8 Flash smoke run completed, with every saved score independently recomputed from its trace. A separate three-repeat suite also completed: 84 case scores and pass^k were independently verified; full results are documented in the guide. It must not overwrite or be pooled with v1 results.
