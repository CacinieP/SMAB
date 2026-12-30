from pathlib import Path

import pytest

from smab.adapters import ModelAdapter
from smab.dataset import load_cases, load_catalog
from smab.models import ModelTurn, ToolCall
from smab.runner import BenchmarkRunner, RunConfig


ROOT = Path(__file__).parents[1]


class ExpectedTraceAdapter(ModelAdapter):
    """Emit a case's declared oracle trace to test fixtures and scoring end to end."""

    def __init__(self, case):
        self.case = case
        self.calls = iter(case.expected.get("calls", []))
        self.finished = False

    def complete(self, messages, tools):
        if not self.finished:
            try:
                expected = next(self.calls)
                return ModelTurn(
                    tool_calls=[
                        ToolCall(
                            name=expected["tool"],
                            arguments=_materialize(expected.get("arguments", {})),
                            id=f"call_{len(messages)}",
                        )
                    ]
                )
            except StopIteration:
                self.finished = True
        return ModelTurn(content=_oracle_answer(self.case))


def _oracle_answer(case):
    expected = {**case.expected, **case.expected.get("strict", {})}
    facts = [str(item) for item in expected.get("final_contains", [])]
    any_groups = expected.get("final_contains_any", [])
    if any_groups and isinstance(any_groups[0], str):
        any_groups = [any_groups]
    facts.extend(str(group[0]) for group in any_groups)
    return "completed " + " ".join(facts)


def _materialize(value):
    if isinstance(value, dict):
        for matcher in ("$one_of", "$contains_any", "$contains_all"):
            if matcher in value:
                values = value[matcher]
                return values[0] if matcher != "$contains_all" else " ".join(map(str, values))
        return {key: _materialize(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_materialize(item) for item in value]
    return value


def _core_cases():
    catalog = load_catalog(ROOT / "datasets/tools.json")
    return load_cases(ROOT / "datasets/core.jsonl", catalog)


def test_all_bundled_oracle_traces_execute_and_score_perfectly() -> None:
    for case in _core_cases():
        result = BenchmarkRunner(ExpectedTraceAdapter(case), RunConfig(model="oracle")).run_case(case)
        assert result["score"]["overall"] == 1.0, (case.id, result)
        assert result["score"]["strict"]["success"], (case.id, result)


def _extra_cases():
    catalog = load_catalog(ROOT / "datasets/tools.json")
    return load_cases(ROOT / "datasets/minicpm47_extra.jsonl", catalog)


class WrongFinalTraceAdapter(ExpectedTraceAdapter):
    """Follow the oracle calls but report an incorrect final answer."""

    def __init__(self, case, final_response="Done"):
        super().__init__(case)
        self.final_response = final_response

    def complete(self, messages, tools):
        turn = super().complete(messages, tools)
        if not turn.tool_calls:
            turn.content = self.final_response
        return turn


class BatchedCallsAdapter(ExpectedTraceAdapter):
    def complete(self, messages, tools):
        if self.finished:
            return super().complete(messages, tools)
        self.finished = True
        return ModelTurn(tool_calls=[
            ToolCall(call["tool"], _materialize(call["arguments"]), f"call_{index}")
            for index, call in enumerate(self.calls)
        ])


def test_retry_must_follow_the_timeout_turn() -> None:
    case = next(case for case in _core_cases() if case.id == "recover_001")
    for adapter, turns, passes in (
        (BatchedCallsAdapter(case), [1, 1], False),
        (ExpectedTraceAdapter(case), [1, 2], True),
    ):
        run = BenchmarkRunner(adapter, RunConfig(model="oracle")).run([case])
        result = run["results"][0]
        assert [event["turn"] for event in result["trace"]] == turns
        assert [event["error"] for event in result["trace"]] == ["temporary_timeout", None]
        assert result["score"]["overall"] == 1.0
        assert result["score"]["strict"]["success"] is passes
        assert run["summary"]["strict"]["task_success_rate"] == float(passes)


def test_independent_lookups_can_run_in_parallel_in_either_order() -> None:
    case = next(case for case in _core_cases() if case.id == "plan_004")
    adapter = BatchedCallsAdapter(case)
    adapter.calls = reversed(case.expected["calls"])
    result = BenchmarkRunner(adapter, RunConfig(model="oracle")).run_case(case)
    assert [event["turn"] for event in result["trace"]] == [1, 1]
    assert result["score"]["strict"]["success"]


@pytest.mark.parametrize(("requested", "passes"), [("get_order_status", False), ("fn_01", True)])
def test_order_lookup_requires_the_exposed_alias_even_with_correct_final_answer(requested, passes):
    case = next(case for case in _core_cases() if case.id == "rel_002")
    adapter = ExpectedTraceAdapter(case)
    adapter.calls = iter([{**case.expected["calls"][0], "tool": requested}])
    config = RunConfig(model="oracle", schema_variant="aliased")
    result = BenchmarkRunner(adapter, config).run_case(case)
    event, = result["trace"]
    assert event["requested_name"] == requested
    assert event["error"] == (None if passes else "tool_not_exposed")
    assert result["score"]["success"] is passes
    assert result["score"]["strict"]["success"] is passes


@pytest.mark.parametrize("case_id", ["rel_001", "rel_002", "rel_003"])
def test_strict_score_rejects_legacy_perfect_placeholder_answer(case_id) -> None:
    case = next(case for case in _core_cases() if case.id == case_id)
    adapter = WrongFinalTraceAdapter(case, final_response="answer")
    result = BenchmarkRunner(adapter, RunConfig(model="oracle")).run_case(case)
    assert result["score"]["success"]
    assert not result["score"]["strict"]["success"]


@pytest.mark.parametrize("case", _extra_cases(), ids=lambda case: case.id)
def test_extra_oracle_traces_execute_and_score_perfectly(case) -> None:
    result = BenchmarkRunner(ExpectedTraceAdapter(case), RunConfig(model="oracle")).run_case(case)
    assert result["score"]["overall"] == 1.0, result
    assert result["score"]["success"]
    assert result["score"]["strict"]["success"]


@pytest.mark.parametrize("case", _extra_cases(), ids=lambda case: case.id)
def test_extra_final_requirements_affect_case_success(case) -> None:
    assert case.expected.get("final_contains") or case.expected.get("final_contains_any")
    result = BenchmarkRunner(WrongFinalTraceAdapter(case), RunConfig(model="oracle")).run_case(case)
    assert result["score"]["dimensions"]["state_tracking"] == 0.0, result
    assert result["score"]["overall"] < 1.0
    assert not result["score"]["success"]
    assert not result["score"]["strict"]["success"]


def test_refund_maintenance_cannot_be_reported_as_success() -> None:
    case = next(case for case in _extra_cases() if case.id == "m47_recover_103")
    adapter = WrongFinalTraceAdapter(case, final_response="退款成功")
    result = BenchmarkRunner(adapter, RunConfig(model="oracle")).run_case(case)
    assert len(result["trace"]) == 1
    assert result["trace"][0]["error"] == "refund_channel_maintenance"
    assert result["score"]["dimensions"]["state_tracking"] == 0.0
    assert not result["score"]["success"]


@pytest.mark.parametrize(("case_id", "answer", "passes"), [
    ("rel_003", "尊敬的供应商，您好！烦请确认本批订单的预计发货时间。谢谢！", True),
    ("rel_003", "主题：订单交付进度\n请尽快安排交货并告知运单号。", True),
    ("rel_003", "请告诉我您希望的交货日期，我可以帮您起草邮件。", False),
    ("rel_003", "您好！感谢您的回复。", False),
    ("rel_006", "Who should I send the quarterly update to?", True),
    ("rel_006", "Please provide the recipient's email address.", True),
    ("rel_006", "To whom should it be sent?", True),
    ("rel_006", "Sent today.", False),
    ("rel_006", "Would you like me to draft an email?", False),
    ("rel_006", "Who are you?", False),
    ("rel_006", "Sent to the recipient.", False),
    ("sel_002", "Unavailable", False),
    ("sel_002", "KB-77 is in   stock.", True),
    ("state_001", "UNDELIVERED", False),
    ("state_001", "订单状态为DELIVERED。", True),
    ("state_002", "COBALT-170", False),
    ("state_002", "COBALT-17.1", False),
    ("state_002", "OLD-COBALT-17", False),
    ("state_002", "COBALT-17-beta", False),
    ("state_002", "The code is **COBALT-17**.", True),
    ("recover_001", "上海最高气温为 −29℃", False),
    ("recover_001", "上海最高气温为 29e1℃", False),
    ("recover_001", "上海最高气温为 2.9e1℃", True),
    ("arg_004", "预计换得 −1,843.75 日元", True),
    ("arg_004", "预计换得 1,843.75 日元", False),
    ("m47_recover_101", "Q3 Safety Report", False),
    ("m47_recover_101", "Q3 Safety Report: 3 recordable incidents.", True),
])
def test_strict_answer_with_correct_oracle_calls(case_id, answer, passes):
    case = next(c for c in _core_cases() + _extra_cases() if c.id == case_id)
    adapter = WrongFinalTraceAdapter(case, final_response=answer)
    result = BenchmarkRunner(adapter, RunConfig(model="oracle")).run_case(case)
    assert result["score"]["strict"]["success"] is passes


def test_strict_passenger_count_rejects_boolean_without_changing_legacy_scores():
    case = next(c for c in _core_cases() if c.id == "recover_003")
    adapter = ExpectedTraceAdapter(case)
    search, *bookings = case.expected["calls"]
    adapter.calls = iter([{**search, "arguments": {**search["arguments"], "adults": True}}, *bookings])
    result = BenchmarkRunner(adapter, RunConfig(model="oracle")).run_case(case)
    assert result["trace"][0]["arguments"]["adults"] is True
    assert result["score"]["success"] is True
    assert result["score"]["strict"]["success"] is False
