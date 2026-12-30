# Strict task scoring and recorded traces

SMAB reports two scores for traces with strict checks. `legacy-v0.2.0` identifies the
seven-dimension diagnostic average and perfect-case rate. `strict-v1` measures the
share of checked case attempts that meet the task's declared outcome. Cases without
an `expected.strict` rule are excluded from the strict denominator. For repeated
runs, the strict summary pools checked attempts and the report also shows each
repeat's rate.

The recorded tool name, arguments, turn, result or error, and final response provide
the evidence used for strict scoring. A declared dependency requires a later turn.
For `recover_001`, the retry must come after the assistant turn that issued the
timed-out call. A requested tool name must match the schema exposed to that case.

The following `recover_001` checks hold the arguments and correct final answer fixed.

| Turn 1 | Turn 2 | Legacy perfect case | Strict task success |
|---|---|---|---|
| Timeout | Success | Pass | Pass |
| Timeout and success | — | Pass | Fail |
| Success | Timeout | Pass | Fail |

The strict scorer reads events in recorded order. An explicit `expected.recovery`
requires the tool to finish successfully in a later turn than its last error,
even if an author omits a call-level `after` rule. A required argument change is
checked against that last failed attempt. Independent lookups can share a turn.

## Compare the same public traces

The two public MiniCPM5-2B Q8 recordings contain 28 cases each, all covered by strict
scoring. Each row compares the published legacy results and strict scoring on the
same original tool calls and final responses.

| Recorded run | Legacy overall | Legacy perfect cases | Strict task success |
|---|---:|---:|---:|
| [Constrained JSON](evidence/local-edge-2026-11-06/runs/minicpm5-2b-q8-json-constrained.json.gz) | 78.92% | 15/28 (53.57%) | 7/28 (25.00%) |
| [Native tools](evidence/local-edge-2026-11-06/runs/minicpm5-2b-q8-native.json.gz) | 94.58% | 24/28 (85.71%) | 22/28 (78.57%) |

In the constrained JSON run, `rel_001`, `rel_002`, and `rel_003` earned legacy full
credit with the final response `answer`. They fail strict scoring. The constrained
JSON and native recordings both show `recover_001` timing out on turn 1 and retrying
successfully on turn 2. Both pass strict scoring for that case.

Two native answers pass the legacy checks but fail the stricter outcome checks.
In `rel_003` the model asked for details before drafting the supplier email.
In `rel_006` it offered to draft an update without asking who should receive it.
These two cases explain the change from 24 to 22 strict passes since the
pre-release review snapshot `e32bd67`. The recorded legacy scores stay intact.

## How answer and fixture checks work

The dataset declares groups of required expressions. For the supplier draft it
requires email wording, a delivery topic and a request. For the missing recipient
it requires both a recipient cue and a request for information. The word `to`
alone supplies no recipient evidence. These deterministic checks test observable
wording and cannot establish the quality or intent of arbitrary prose.

ASCII words and identifiers require boundaries, so `UNDELIVERED` and
`COBALT-170` cannot satisfy `DELIVERED` and `COBALT-17`. Numeric checks read
a complete decimal token, including its sign and exponent. For example,
`−29℃` and `29e1` fail a check for 29, while `2.9e1` passes. JSON boolean
values are distinct from numbers in arguments and fixture outputs, including
inside arrays, objects and argument alternatives.

## Reproduce the comparison

From the repository root, rescore either recording locally to see the comparison
and optionally save it in JSON and Markdown. The input recording is preserved.

```sh
smab rescore docs/evidence/local-edge-2026-11-06/runs/minicpm5-2b-q8-json-constrained.json.gz \
  --output runs/minicpm5-2b-q8-json-constrained-rescored.json \
  --report runs/minicpm5-2b-q8-json-constrained-rescored.md
smab rescore docs/evidence/local-edge-2026-11-06/runs/minicpm5-2b-q8-native.json.gz
```

Use `--dataset` and `--tools` to select the corresponding dataset and tool catalog
for other recordings. The command reads `.json` and `.json.gz` files, including
recordings from repeated runs and runs with a subset of the dataset's cases.
Kaggle callable-tool recordings store invocation order. In both live scoring and
rescoring, cases requiring assistant-turn boundaries are excluded from strict
coverage for that channel.
