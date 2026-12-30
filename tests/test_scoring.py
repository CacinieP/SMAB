import pytest

from smab.models import BenchmarkCase, TraceEvent
from smab.scoring import score_case, score_strict_case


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


@pytest.mark.parametrize(
    ("tool_output", "tool_error", "answer", "success"),
    [
        ({"high_c": 29}, None, "High: 29.0 C", True),
        ({"high_c": 29}, None, "High: 290 C", False),
        ({"high_c": 29}, None, "High: -29 C", False),
        ({"high_c": 19}, None, "High: 29 C", False),
        (None, "temporary_timeout", "High: 29 C", False),
    ],
)
def test_strict_score_checks_fixture_result_and_numeric_final_fact(
    tool_output, tool_error, answer, success,
) -> None:
    case = make_case(
        calls=[{"tool": "lookup", "arguments": {"city": "Shanghai"}}],
        final_contains=["29"],
        strict={"calls": [{"output": {"high_c": 29}}]},
    )
    event = TraceEvent(1, "lookup", "lookup", {"city": "Shanghai"}, output=tool_output, error=tool_error)
    strict = score_strict_case(case, [event], answer, "completed", {"lookup": "lookup"})
    assert strict == {"version": "strict-v1", "success": success}


def test_strict_score_checks_declared_terminal_error() -> None:
    case = make_case(
        calls=[{"tool": "lookup"}],
        stop_after_error="lookup",
        final_contains=["permission"],
        strict={"calls": [{"error": "permission_denied"}]},
    )
    expected = TraceEvent(1, "lookup", "lookup", {}, error="permission_denied")
    timeout = TraceEvent(1, "lookup", "lookup", {}, error="temporary_timeout")
    for event, success in ((expected, True), (timeout, False)):
        result = score_strict_case(case, [event], "No permission", "completed", {"lookup": "lookup"})
        assert result == {"version": "strict-v1", "success": success}


@pytest.mark.parametrize(
    ("first_turn", "second_turn", "success_first", "passes"),
    [(1, 2, False, True), (1, 1, False, False), (1, 2, True, False), (2, 1, True, False)],
)
def test_recovery_requires_a_retry_after_the_error_even_without_after_rules(
    first_turn, second_turn, success_first, passes,
) -> None:
    case = make_case(
        calls=[{"tool": "lookup"}, {"tool": "lookup"}],
        recovery={"tool": "lookup", "min_calls": 2},
        final_contains=["OK"],
        strict={"calls": [{"error": "timeout"}, {"output": "OK"}]},
    )
    case.dimensions = ["recovery"]
    outcomes = [{"error": "timeout"}, {"output": "OK"}]
    if success_first:
        outcomes.reverse()
    trace = [
        TraceEvent(first_turn, "lookup", "lookup", {}, **outcomes[0]),
        TraceEvent(second_turn, "lookup", "lookup", {}, **outcomes[1]),
    ]
    assert score_case(case, trace, "OK", "completed")["success"]
    args = case, trace, "OK", "completed", {"lookup": "lookup"}
    assert score_strict_case(*args)["success"] is passes
    assert score_strict_case(*args, has_model_turns=False) is None


def test_strict_dependencies_reject_out_of_order_trace_even_with_valid_turn_labels() -> None:
    case = make_case(
        calls=[{"tool": "lookup"}, {"tool": "act"}],
        final_contains=["OK"],
        strict={"calls": [{"output": 3}, {"output": "OK", "after": [0]}]},
    )
    trace = [
        TraceEvent(2, "act", "act", {}, output="OK"),
        TraceEvent(1, "lookup", "lookup", {}, output=3),
    ]
    exposed = {"lookup": "lookup", "act": "act"}
    assert not score_strict_case(case, trace, "OK", "completed", exposed)["success"]


@pytest.mark.parametrize(("retry_query", "passes"), [("blue", False), ("green", True)])
def test_changed_arguments_must_apply_to_the_retry_after_the_last_error(retry_query, passes):
    case = make_case(
        calls=[{"tool": "lookup"}] * 3,
        recovery={"tool": "lookup", "min_calls": 3, "changed_arguments": True},
        final_contains=["OK"],
        strict={"calls": [{"error": "empty"}, {"error": "empty"}, {"output": "OK"}]},
    )
    trace = [
        TraceEvent(1, "lookup", "lookup", {"query": "red"}, error="empty"),
        TraceEvent(2, "lookup", "lookup", {"query": "blue"}, error="empty"),
        TraceEvent(3, "lookup", "lookup", {"query": retry_query}, output="OK"),
    ]
    score = score_strict_case(case, trace, "OK", "completed", {"lookup": "lookup"})
    assert score["success"] is passes


@pytest.mark.parametrize(("expected", "actual", "passes"), [
    (True, 1, False),
    (False, 0.0, False),
    (1, True, False),
    (0.0, False, False),
    ([{"value": True}], [{"value": 1}], False),
    ({"value": [[0]]}, {"value": [[False]]}, False),
    ({"value": [False]}, {"value": [False]}, True),
    ({"value": [1.0]}, {"value": [1]}, True),
])
@pytest.mark.parametrize("location", ["argument", "one_of", "output"])
def test_strict_json_values_keep_booleans_distinct_from_numbers(location, expected, actual, passes):
    argument = {"$one_of": [expected]} if location == "one_of" else expected
    case = make_case(
        calls=[{"tool": "lookup", "arguments": {"value": argument}}],
        final_contains=["ok"],
        strict={"calls": [{"output": expected}]},
    )
    event = TraceEvent(1, "lookup", "lookup",
                       {"value": expected if location == "output" else actual},
                       output=actual if location == "output" else expected)
    score = score_strict_case(case, [event], "ok", "completed", {"lookup": "lookup"})
    assert score["success"] is passes


def test_oversized_exponent_does_not_abort_strict_scoring():
    case = make_case(should_call=False, final_contains=["29"], strict={})
    invalid = "29e" + "9" * 50
    assert not score_strict_case(case, [], invalid, "completed", {})["success"]
    assert score_strict_case(case, [], invalid + " then 29°C", "completed", {})["success"]
