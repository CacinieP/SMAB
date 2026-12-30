import json
from pathlib import Path

import pytest

from smab.dataset import DatasetError, dataset_summary, load_cases, load_catalog


ROOT = Path(__file__).parents[1]


def test_bundled_dataset_is_valid_and_balanced() -> None:
    catalog = load_catalog(ROOT / "datasets/tools.json")
    cases = load_cases(ROOT / "datasets/core.jsonl", catalog)
    summary = dataset_summary(cases)

    assert summary["cases"] == 28
    assert set(summary["categories"]) == {
        "relevance",
        "selection",
        "arguments",
        "planning",
        "state_tracking",
        "recovery",
        "stopping",
    }
    assert summary["splits"] == {"core": 17, "ood": 11}
    assert summary["languages"] == {"en": 10, "zh": 18}


def test_filters_are_applied() -> None:
    catalog = load_catalog(ROOT / "datasets/tools.json")
    cases = load_cases(ROOT / "datasets/core.jsonl", catalog, split="ood", categories={"recovery"})
    assert {case.id for case in cases} == {"recover_002", "recover_004"}


def test_unknown_tool_is_rejected(tmp_path: Path) -> None:
    dataset = tmp_path / "bad.jsonl"
    dataset.write_text(
        '{"id":"x","category":"selection","prompt":"x","tools":["missing"],'
        '"expected":{},"dimensions":["selection"]}\n',
        encoding="utf-8",
    )
    with pytest.raises(DatasetError, match="unknown tools"):
        load_cases(dataset, {})


@pytest.mark.parametrize(
    ("strict", "message"),
    [
        ({}, "an expected error and a success"),
        ({"calls": [{"error": "timeout"}, {"error": "timeout"}]}, "an expected error and a success"),
        ({"calls": []}, "one rule per expected call"),
        ({"calls": [{"after": [1]}, {}]}, "earlier expected call indices"),
        ({"calls": [{"output": {}, "error": "timeout"}, {}]}, "either an output or a non-empty error"),
        ({"final_contains": ["  "]}, "non-empty strings"),
        ({"final_contains": []}, "at least one final-answer fact"),
    ],
)
def test_strict_specs_are_validated(tmp_path: Path, strict, message) -> None:
    source = ROOT / "datasets/core.jsonl"
    recovery = next(line for line in source.read_text(encoding="utf-8").splitlines()
                    if '"id":"recover_001"' in line)
    case = json.loads(recovery)
    case["expected"]["strict"] = strict
    path = tmp_path / "case.jsonl"
    path.write_text(json.dumps(case), encoding="utf-8")
    with pytest.raises(DatasetError, match=message):
        load_cases(path, load_catalog(ROOT / "datasets/tools.json"))


@pytest.mark.parametrize("recovery", [
    {}, {"tool": "other"}, {"tool": "get_weather", "min_calls": 1},
    {"tool": "get_weather", "min_calls": 3}, {"tool": "get_weather", "changed_arguments": "no"},
])
def test_strict_recovery_requires_a_valid_retry_spec(tmp_path: Path, recovery) -> None:
    source = ROOT / "datasets/core.jsonl"
    case = next(json.loads(line) for line in source.read_text(encoding="utf-8").splitlines()
                if '"id":"recover_001"' in line)
    case["expected"]["recovery"] = recovery
    path = tmp_path / "case.jsonl"
    path.write_text(json.dumps(case), encoding="utf-8")
    with pytest.raises(DatasetError, match="recovery"):
        load_cases(path, load_catalog(ROOT / "datasets/tools.json"))
