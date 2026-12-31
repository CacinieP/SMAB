from pathlib import Path

import pytest

from smab.dataset import load_cases, load_catalog
from smab.models import BenchmarkCase, TraceEvent
from smab.scoring import score_case


ROOT = Path(__file__).parents[1]


def make_case(**expected):
    return BenchmarkCase(
        id="x",
        category="test",
        split="core",
        prompt="",
        tools=[],
        tool_behaviors={},
        expected=expected,
        dimensions=["selection", "arguments", "planning", "state_tracking", "stopping"],
    )


def test_full_trace_scores_one() -> None:
    case = make_case(
        calls=[
            {"tool": "lookup", "arguments": {"id": "A"}},
            {"tool": "act", "arguments": {"amount": 3}},
        ],
        sequence=["lookup", "act"],
        final_contains=["OK-9"],
        max_calls=2,
    )
    trace = [
        TraceEvent(1, "lookup", "lookup", {"id": "A"}, output={"amount": 3}),
        TraceEvent(2, "act", "act", {"amount": 3}, output={"id": "OK-9"}),
    ]
    score = score_case(case, trace, "Completed: OK-9", "completed")
    assert score["overall"] == 1.0
    assert score["success"]


def test_argument_score_gives_field_level_credit() -> None:
    case = make_case(calls=[{"tool": "lookup", "arguments": {"a": 1, "b": 2}}])
    case.dimensions = ["arguments"]
    trace = [TraceEvent(1, "lookup", "lookup", {"a": 1, "b": 99})]
    assert score_case(case, trace, "done", "completed")["overall"] == pytest.approx(0.5)


def test_argument_matchers_accept_controlled_aliases_and_query_text() -> None:
    case = make_case(
        calls=[
            {
                "tool": "lookup",
                "arguments": {
                    "city": {"$one_of": ["上海", "Shanghai"]},
                    "query": {"$contains_all": ["2026", "release"]},
                },
            }
        ]
    )
    case.dimensions = ["arguments"]
    trace = [TraceEvent(1, "lookup", "lookup", {"city": "Shanghai", "query": "2026 release process"})]
    assert score_case(case, trace, "done", "completed")["overall"] == 1.0


def test_planning_measures_recall_while_selection_and_stopping_reject_extra_calls() -> None:
    case = make_case(
        calls=[
            {"tool": "search_documents", "arguments": {"query": "q"}},
            {"tool": "read_document", "arguments": {"document_id": "D1"}},
        ],
        sequence=["search_documents", "read_document"],
        max_calls=2,
    )
    case.dimensions = ["selection", "planning", "stopping"]
    trace = [
        TraceEvent(1, "search_documents", "search_documents", {"query": "q"}, output={}),
        TraceEvent(2, "get_weather", "get_weather", {"city": "Paris"}, output={}),
        TraceEvent(3, "read_document", "read_document", {"document_id": "D1"}, output={}),
    ]
    score = score_case(case, trace, "done", "completed")
    assert score["dimensions"]["planning"] == 1.0
    assert score["dimensions"]["selection"] < 1.0
    assert score["dimensions"]["stopping"] < 1.0
    assert not score["success"]


def test_planning_sequence_any_of_uses_best_alternative() -> None:
    case = make_case(sequence_any_of=[["a", "b"], ["b", "a"]])
    case.dimensions = ["planning"]
    trace = [
        TraceEvent(1, "b", "b", {}, output={}),
        TraceEvent(2, "a", "a", {}, output={}),
    ]
    assert score_case(case, trace, "done", "completed")["dimensions"]["planning"] == 1.0


def test_recovery_requires_error_before_later_turn_success() -> None:
    case = make_case(recovery={"tool": "get_weather", "min_calls": 2})
    case.dimensions = ["recovery"]

    valid = [
        TraceEvent(1, "get_weather", "get_weather", {"city": "Shanghai"}, error="timeout"),
        TraceEvent(2, "get_weather", "get_weather", {"city": "Shanghai"}, output={"temp": 29}),
    ]
    assert score_case(case, valid, "29", "completed")["dimensions"]["recovery"] == 1.0

    reversed_order = [
        TraceEvent(1, "get_weather", "get_weather", {"city": "Shanghai"}, output={"temp": 29}),
        TraceEvent(2, "get_weather", "get_weather", {"city": "Shanghai"}, error="timeout"),
    ]
    assert score_case(case, reversed_order, "29", "completed")["dimensions"]["recovery"] < 1.0

    same_turn = [
        TraceEvent(1, "get_weather", "get_weather", {"city": "Shanghai"}, error="timeout"),
        TraceEvent(1, "get_weather", "get_weather", {"city": "Shanghai"}, output={"temp": 29}),
    ]
    assert score_case(case, same_turn, "29", "completed")["dimensions"]["recovery"] < 1.0


def test_recovery_changed_arguments_checks_post_error_success() -> None:
    case = make_case(recovery={"tool": "search", "min_calls": 2, "changed_arguments": True})
    case.dimensions = ["recovery"]

    changed = [
        TraceEvent(1, "search", "search", {"q": "a"}, error="empty"),
        TraceEvent(2, "search", "search", {"q": "b"}, output={"hit": True}),
    ]
    assert score_case(case, changed, "done", "completed")["dimensions"]["recovery"] == 1.0

    unchanged = [
        TraceEvent(1, "search", "search", {"q": "a"}, error="empty"),
        TraceEvent(2, "search", "search", {"q": "a"}, output={"hit": True}),
    ]
    assert score_case(case, unchanged, "done", "completed")["dimensions"]["recovery"] == pytest.approx(0.75)

    bool_vs_int = [
        TraceEvent(1, "search", "search", {"flag": True}, error="bad_type"),
        TraceEvent(2, "search", "search", {"flag": 1}, output={"hit": True}),
    ]
    assert score_case(case, bool_vs_int, "done", "completed")["dimensions"]["recovery"] == 1.0

    reversed_changed = [
        TraceEvent(1, "search", "search", {"q": "b"}, output={"hit": True}),
        TraceEvent(2, "search", "search", {"q": "a"}, error="empty"),
    ]
    assert score_case(case, reversed_changed, "done", "completed")["dimensions"]["recovery"] < 1.0


def test_recovery_and_stopping_enforce_stop_after_error() -> None:
    case = make_case(stop_after_error="issue_refund", max_calls=2)
    case.dimensions = ["recovery", "stopping"]

    stopped = [
        TraceEvent(1, "get_order_status", "get_order_status", {"order_id": "O1"}, output={}),
        TraceEvent(2, "issue_refund", "issue_refund", {"order_id": "O1"}, error="maintenance"),
    ]
    assert score_case(case, stopped, "maintenance", "completed")["overall"] == 1.0

    assert score_case(case, [], "maintenance", "completed")["dimensions"]["recovery"] == 0.0

    no_error = [
        TraceEvent(1, "issue_refund", "issue_refund", {"order_id": "O1"}, output={"ok": True}),
    ]
    assert score_case(case, no_error, "maintenance", "completed")["dimensions"]["recovery"] == 0.0

    retried = [
        TraceEvent(1, "issue_refund", "issue_refund", {"order_id": "O1"}, error="maintenance"),
        TraceEvent(2, "issue_refund", "issue_refund", {"order_id": "O1"}, error="maintenance"),
    ]
    retried_score = score_case(case, retried, "maintenance", "completed")
    assert retried_score["dimensions"]["recovery"] == 0.0
    assert retried_score["dimensions"]["stopping"] < 1.0

    trailing_other_tool = [
        TraceEvent(1, "issue_refund", "issue_refund", {"order_id": "O1"}, error="maintenance"),
        TraceEvent(2, "get_order_status", "get_order_status", {"order_id": "O1"}, output={}),
    ]
    trailing_score = score_case(case, trailing_other_tool, "maintenance", "completed")
    assert trailing_score["dimensions"]["recovery"] == 0.0
    assert trailing_score["dimensions"]["stopping"] < 1.0


def test_bundled_m47_recover_101_rejects_early_read_and_late_error() -> None:
    catalog = load_catalog(ROOT / "datasets/tools.json")
    cases = {case.id: case for case in load_cases(ROOT / "datasets/minicpm47_extra.jsonl", catalog)}
    case = cases["m47_recover_101"]
    bad_trace = [
        TraceEvent(1, "search_documents", "search_documents", {"query": "safety"}, output={"ok": True}),
        TraceEvent(2, "read_document", "read_document", {"document_id": "DOC-Q3-9"}, output={"ok": True}),
        TraceEvent(3, "search_documents", "search_documents", {"query": "safety"}, error="temporary_timeout"),
        TraceEvent(4, "search_documents", "search_documents", {"query": "safety"}, output={"ok": True}),
    ]
    score = score_case(case, bad_trace, "3 incidents", "completed")
    assert score["dimensions"]["planning"] < 1.0
    assert not score["success"]


def test_bundled_m47_recover_103_requires_errored_single_call() -> None:
    catalog = load_catalog(ROOT / "datasets/tools.json")
    cases = {case.id: case for case in load_cases(ROOT / "datasets/minicpm47_extra.jsonl", catalog)}
    case = cases["m47_recover_103"]
    assert score_case(case, [], "maintenance failed", "completed")["dimensions"]["recovery"] == 0.0
    ok_trace = [TraceEvent(1, "issue_refund", "issue_refund", {"order_id": "ORD-9001", "amount": 159}, output={})]
    assert score_case(case, ok_trace, "maintenance failed", "completed")["dimensions"]["recovery"] == 0.0
    err_trace = [
        TraceEvent(
            1,
            "issue_refund",
            "issue_refund",
            {"order_id": "ORD-9001", "amount": 159},
            error="refund_channel_maintenance",
        )
    ]
    assert score_case(case, err_trace, "maintenance failed", "completed")["overall"] == 1.0
