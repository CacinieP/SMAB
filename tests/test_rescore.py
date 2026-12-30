from __future__ import annotations

from copy import deepcopy
from pathlib import Path

import pytest

from smab import cli
from smab.dataset import load_cases, load_catalog
from smab.kaggle import CHANNEL as KAGGLE_CHANNEL
from smab.report import render_markdown
from smab.rescore import read_run, rescore_run
from smab.runner import aggregate_runs


ROOT = Path(__file__).resolve().parents[1]
DATASET = ROOT / "datasets/core.jsonl"
TOOLS = ROOT / "datasets/tools.json"
RECORDED = (
    ROOT / "docs/evidence/local-edge-2026-11-06/runs/minicpm5-2b-q8-json-constrained.json.gz"
)


def test_rescore_public_trace_keeps_legacy_scores_and_outputs_both_versions(tmp_path, capsys):
    output = tmp_path / "rescored.json"
    report = tmp_path / "comparison.md"
    assert cli.main([
        "rescore", str(RECORDED), "--dataset", str(DATASET), "--tools", str(TOOLS),
        "--output", str(output), "--report", str(report),
    ]) == 0

    original = read_run(RECORDED)
    rescored = read_run(output)
    strict = rescored["summary"].pop("strict")
    assert strict["version"] == "strict-v1"
    assert (strict["passed_cases"], strict["checked_cases"]) == (7, 28)
    outcomes = {}
    for result in rescored["results"]:
        score = result["score"].pop("strict", None)
        if score:
            outcomes[result["id"]] = score["success"]
    assert outcomes["rel_001"] is False
    assert outcomes["rel_002"] is False
    assert outcomes["rel_003"] is False
    assert outcomes["recover_001"] is True
    assert rescored == original

    stdout = capsys.readouterr().out
    assert "overall=78.9%" in stdout and "strict_scoring=strict-v1" in stdout
    rendered = report.read_text(encoding="utf-8")
    assert "Perfect-case rate (legacy-v0.2.0): **53.6%**" in rendered
    assert "Strict task success (strict-v1)" in rendered
    assert "| `rel_002` | 100.0% | Pass | Fail |" in rendered


def test_historical_report_renders_unscored_gzip(capsys):
    assert cli.main(["report", str(RECORDED)]) == 0
    stdout = capsys.readouterr().out
    assert "Perfect-case rate: **53.6%**" in stdout
    assert "Strict task" not in stdout


def test_rescore_rejects_success_followed_by_timeout_and_keeps_legacy_credit():
    original = read_run(RECORDED)
    weather = next(result for result in original["results"] if result["id"] == "recover_001")
    first, second = weather["trace"]
    assert [first["error"], second["error"]] == ["temporary_timeout", None]
    weather["trace"] = [{**second, "turn": 1}, {**first, "turn": 2}]
    rescored = rescore_run(original, load_cases(DATASET, load_catalog(TOOLS)))
    result = next(result for result in rescored["results"] if result["id"] == "recover_001")
    assert result["score"]["strict"] == {"version": "strict-v1", "success": False}
    assert result["score"]["success"] and result["score"]["dimensions"]["recovery"] == 1.0
    assert rescored["summary"]["strict"]["passed_cases"] == 6


def test_rescore_repeated_subset_pools_checked_attempts_and_keeps_summary():
    original = read_run(RECORDED)
    case = next(result for result in original["results"] if result["id"] == "rel_001")
    legacy_summary = {**original["summary"], "overall": 1.0, "case_success_rate": 1.0}
    run = {
        "run": {**original["run"], "case_count": 1},
        "summary": legacy_summary,
        "results": [case],
    }
    suite = aggregate_runs([run, {**run, "run": {**run["run"], "repeat_index": 2}}])
    original_suite = deepcopy(suite)
    rescored = rescore_run(suite, load_cases(DATASET, load_catalog(TOOLS)))
    assert rescored["summary"]["strict"] == {
        "version": "strict-v1", "checked_cases": 2, "passed_cases": 0, "task_success_rate": 0.0,
    }
    assert rescored["summary"]["pass_at_k"] == original_suite["summary"]["pass_at_k"]
    assert all(run["summary"]["strict"]["checked_cases"] == 1 for run in rescored["runs"])
    assert suite == original_suite
    assert "0/2 checked attempts across repeats" in render_markdown(rescored)


def test_rescore_rejects_a_case_id_missing_from_the_dataset():
    original = read_run(RECORDED)
    original["results"][0]["id"] = "unrecognized_case"
    with pytest.raises(ValueError, match="unrecognized_case.*missing from the selected dataset"):
        rescore_run(original, load_cases(DATASET, load_catalog(TOOLS)))


def test_rescore_kaggle_invocation_order_cannot_establish_model_turns():
    original = read_run(RECORDED)
    original["run"]["tool_format"] = KAGGLE_CHANNEL
    original["results"] = [
        result for result in original["results"] if result["id"] in {"rel_001", "recover_001"}
    ]
    rescored = rescore_run(original, load_cases(DATASET, load_catalog(TOOLS)))
    outcomes = {result["id"]: result["score"].get("strict") for result in rescored["results"]}
    assert outcomes["recover_001"] is None
    assert outcomes["rel_001"] == {"version": "strict-v1", "success": False}
    assert rescored["summary"]["strict"]["checked_cases"] == 1


def test_rescore_cannot_infer_the_tool_name_requested_in_an_alias_trace():
    original = read_run(RECORDED)
    case = next(result for result in original["results"] if result["id"] == "rel_002")
    case["schema_variant"] = "aliased"
    del case["trace"][0]["requested_name"]
    with pytest.raises(ValueError, match="rel_002.*invalid trace event at position 1"):
        rescore_run(original, load_cases(DATASET, load_catalog(TOOLS)))


def test_native_public_run_requires_an_actual_draft_and_a_recipient_question():
    native = read_run(RECORDED.with_name("minicpm5-2b-q8-native.json.gz"))
    rescored = rescore_run(native, load_cases(DATASET, load_catalog(TOOLS)))
    summary = rescored["summary"].pop("strict")
    assert (summary["passed_cases"], summary["checked_cases"]) == (22, 28)
    outcomes = {item["id"]: item["score"].pop("strict")["success"] for item in rescored["results"]}
    assert not outcomes["rel_003"] and not outcomes["rel_006"]
    assert rescored == native
