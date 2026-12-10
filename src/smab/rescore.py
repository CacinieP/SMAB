from __future__ import annotations

import gzip
import json
import zlib
from pathlib import Path
from typing import Any

from .kaggle import CHANNEL as KAGGLE_CHANNEL
from .models import BenchmarkCase, TraceEvent
from .perturb import perturb_tools
from .runner import summarize_strict_scores
from .scoring import score_strict_case


def read_run(path: str | Path) -> dict[str, Any]:
    path = Path(path)
    if path.suffix == ".gz":
        try:
            with gzip.open(path, "rt", encoding="utf-8") as stream:
                run = json.load(stream)
        except (EOFError, zlib.error) as exc:
            raise ValueError(f"Invalid compressed run {path}: {exc}") from exc
    else:
        run = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(run, dict):
        raise ValueError(f"Recorded run {path} must be a JSON object")
    return run


def rescore_run(run: dict[str, Any], cases: list[BenchmarkCase]) -> dict[str, Any]:
    """Add strict scores to the recorded results without replaying calls or changing legacy scores."""
    cases_by_id = {case.id: case for case in cases}
    has_model_turns = run.get("channel") != KAGGLE_CHANNEL
    if "suite" not in run:
        return _rescore_single_run(run, cases_by_id, has_model_turns)

    repeats = run.get("runs")
    if not isinstance(repeats, list) or not repeats:
        raise ValueError("Recorded suite must contain a nonempty list of runs")

    rescored = [_rescore_single_run(repeat, cases_by_id, has_model_turns) for repeat in repeats]
    results = [result for repeat in rescored for result in repeat["results"]]
    return {**run, "runs": rescored, "summary": _with_strict_summary(run, results)}


def _rescore_single_run(
    run: Any, cases: dict[str, BenchmarkCase], has_model_turns: bool,
) -> dict[str, Any]:
    if not isinstance(run, dict) or not isinstance(run.get("run"), dict):
        raise ValueError("Recorded run must contain run metadata")
    original_results = run.get("results")
    if not isinstance(original_results, list) or not original_results:
        raise ValueError("Recorded run must contain a nonempty list of results")

    metadata = run["run"]
    has_model_turns = has_model_turns and metadata.get("tool_format") != KAGGLE_CHANNEL
    results = []
    seen = set()
    for result in original_results:
        case_id = result.get("id") if isinstance(result, dict) else None
        if not isinstance(case_id, str) or case_id not in cases:
            raise ValueError(f"Recorded case ID {case_id!r} is missing from the selected dataset")
        if case_id in seen:
            raise ValueError(f"Recorded run contains duplicate case ID {case_id!r}")
        seen.add(case_id)

        score = result.get("score")
        if not isinstance(score, dict):
            raise ValueError(f"Recorded case {case_id!r} is missing its legacy score")
        legacy_score = score.copy()
        legacy_score.pop("strict", None)
        case = cases[case_id]
        if "strict" in case.expected:
            trace = _read_trace(result.get("trace"), case_id)
            final_response = result.get("final_response")
            stop_reason = result.get("stop_reason")
            if "final_response" not in result or (
                final_response is not None and not isinstance(final_response, str)
            ) or not isinstance(stop_reason, str):
                raise ValueError(f"Recorded case {case_id!r} has an invalid final response or stop reason")
            variant = result.get("schema_variant", metadata.get("schema_variant"))
            seed = metadata.get("seed", 0)
            if not isinstance(variant, str) or type(seed) is not int:
                raise ValueError(f"Recorded case {case_id!r} has an invalid schema variant or seed")
            exposed = perturb_tools(case.tools, variant, seed).exposed_to_canonical
            strict = score_strict_case(
                case, trace, final_response, stop_reason, exposed, has_model_turns=has_model_turns
            )
            if strict is not None:
                legacy_score["strict"] = strict
        results.append({**result, "score": legacy_score})

    return {**run, "results": results, "summary": _with_strict_summary(run, results)}


def _read_trace(data: Any, case_id: str) -> list[TraceEvent]:
    if not isinstance(data, list):
        raise ValueError(f"Recorded case {case_id!r} must contain a trace list")
    trace = []
    previous_turn = 0
    for index, event in enumerate(data, start=1):
        if not isinstance(event, dict) or not (
            type(event.get("turn")) is int
            and event["turn"] >= max(1, previous_turn)
            and isinstance(event.get("requested_name"), str)
            and isinstance(event.get("name"), str)
            and isinstance(event.get("arguments"), dict)
            and (event.get("error") is None or isinstance(event["error"], str))
            and (event.get("parse_error") is None or isinstance(event["parse_error"], str))
        ):
            raise ValueError(f"Recorded case {case_id!r} has an invalid trace event at position {index}")
        trace.append(TraceEvent(
            turn=event["turn"],
            requested_name=event["requested_name"],
            name=event["name"],
            arguments=event["arguments"],
            output=event.get("output"),
            error=event.get("error"),
            parse_error=event.get("parse_error"),
        ))
        previous_turn = event["turn"]
    return trace


def _with_strict_summary(run: dict[str, Any], results: list[dict[str, Any]]) -> dict[str, Any]:
    summary = run.get("summary")
    if not isinstance(summary, dict):
        raise ValueError("Recorded run is missing its legacy summary")
    summary = summary.copy()
    summary.pop("strict", None)
    strict = summarize_strict_scores(results)
    if strict is not None:
        summary["strict"] = strict
    return summary
