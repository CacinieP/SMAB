from __future__ import annotations

from typing import Any


LEGACY_SCORING_VERSION = "legacy-v0.2.0"


def render_markdown(run: dict[str, Any]) -> str:
    summary = run["summary"]
    strict = summary.get("strict")
    legacy = f" ({LEGACY_SCORING_VERSION})" if strict else ""
    if "suite" in run:
        suite = run["suite"]
        lines = [
            "# Small Model Agent Bench Repeat Report", "",
            f"- Model: `{suite['model']}`",
            f"- Tool format: `{suite['tool_format']}`",
            f"- Schema variant: `{suite['schema_variant']}`",
            f"- Cases per repeat: {suite['case_count']}",
            f"- Repeats: {suite['repeats']}",
            f"- Overall{legacy}: **{summary['overall_mean']:.1%} ± {summary['overall_stddev']:.1%}**",
            f"- Perfect-case rate{legacy}: **{summary['perfect_case_rate_mean']:.1%} ± {summary['perfect_case_rate_stddev']:.1%}**",
        ]
        if strict:
            lines.append(_strict_markdown_summary(strict, "checked attempts across repeats"))
        header = "| Repeat | Overall | Perfect-case rate |"
        separator = "|---:|---:|---:|"
        if strict:
            header += " Strict task success |"
            separator += "---:|"
        lines.extend(["", "## Individual runs", "", header, separator])
        for item in run["runs"]:
            item_summary = item["summary"]
            row = f"| {item['run']['repeat_index']} | {item_summary['overall']:.1%} | {item_summary['case_success_rate']:.1%} |"
            if strict:
                item_strict = item_summary.get("strict")
                cell = f"{item_strict['task_success_rate']:.1%}" if item_strict else "—"
                row += f" {cell} |"
            lines.append(row)
        pass_at_k = summary.get("pass_at_k", {})
        if pass_at_k:
            reliability = f"{LEGACY_SCORING_VERSION} pass^k" if strict else "pass^k"
            lines.extend(
                [
                    "",
                    f"## Reliability ({reliability})",
                    "",
                    "pass^k estimates how often a case succeeds in every one of k attempts",
                    "using the mean of C(c,k)/C(n,k) over cases (τ-bench's unbiased estimator).",
                    "",
                    "| k | pass^k |",
                    "|---:|---:|",
                ]
            )
            lines.extend(f"| {k} | {value:.1%} |" for k, value in pass_at_k.items())
        return "\n".join(lines) + "\n"
    metadata = run["run"]
    lines = [
        "# Small Model Agent Bench Report",
        "",
        f"- Model: `{metadata['model']}`",
        f"- Tool format: `{metadata['tool_format']}`",
        f"- Schema variant: `{metadata['schema_variant']}`",
        f"- Cases: {metadata['case_count']}",
        f"- Overall score{legacy}: **{summary['overall']:.1%}**",
        f"- Perfect-case rate{legacy}: **{summary['case_success_rate']:.1%}**",
    ]
    if strict:
        lines.append(_strict_markdown_summary(strict, "checked cases"))
    lines.extend([
        "",
        "## Dimension scores",
        "",
        "| Dimension | Score |",
        "|---|---:|",
    ])
    lines.extend(f"| {name} | {score:.1%} |" for name, score in summary["by_dimension"].items())
    lines.extend(
        [
            "",
            "## Generalization and horizon",
            "",
            "| Slice | Score |",
            "|---|---:|",
        ]
    )
    lines.extend(f"| split:{name} | {score:.1%} |" for name, score in summary["by_split"].items())
    lines.extend(f"| expected-calls:{name} | {score:.1%} |" for name, score in summary["by_horizon"].items())
    lines.extend(
        [
            "",
            "## Category scores",
            "",
            "| Category | Score |",
            "|---|---:|",
        ]
    )
    lines.extend(f"| {name} | {score:.1%} |" for name, score in summary["by_category"].items())
    failures = sorted(
        (item for item in run["results"] if not item["score"]["success"]),
        key=lambda item: item["score"]["overall"],
    )
    lines.extend(
        [
            "",
            f"## Lowest-scoring cases{legacy}",
            "",
            "| Case | Category | Score | Stop reason |",
            "|---|---|---:|---|",
        ]
    )
    if failures:
        lines.extend(
            f"| {item['id']} | {item['category']} | {item['score']['overall']:.1%} | {item['stop_reason']} |"
            for item in failures[:10]
        )
    else:
        passed = "all cases passed legacy scoring" if strict else "all cases passed"
        lines.append(f"| — | — | — | {passed} |")
    if strict:
        lines.extend(_strict_case_rows(run["results"], strict["version"]))
    return "\n".join(lines) + "\n"


def render_console_summary(run: dict[str, Any]) -> str:
    summary = run["summary"]
    strict = summary.get("strict")
    strict_line = ""
    if strict:
        strict_line = (
            f"\nlegacy_scoring={LEGACY_SCORING_VERSION}  "
            f"strict_task_success={strict['task_success_rate']:.1%}  "
            f"strict_passed={strict['passed_cases']}/{strict['checked_cases']}  "
            f"strict_scoring={strict['version']}"
        )
    if "suite" in run:
        lines = [
            f"overall_mean={summary['overall_mean']:.1%}  overall_stddev={summary['overall_stddev']:.1%}",
            f"perfect_case_rate_mean={summary['perfect_case_rate_mean']:.1%}  "
            f"perfect_case_rate_stddev={summary['perfect_case_rate_stddev']:.1%}",
        ]
        pass_at_k = summary.get("pass_at_k", {})
        if pass_at_k:
            rendered = "  ".join(f"pass^{k}={value:.1%}" for k, value in pass_at_k.items())
            lines.append(rendered)
        return "\n".join(lines) + strict_line
    dimensions = "  ".join(f"{key}={value:.1%}" for key, value in summary["by_dimension"].items())
    return (
        f"overall={summary['overall']:.1%}  "
        f"perfect_cases={summary['case_success_rate']:.1%}\n{dimensions}{strict_line}"
    )


def _strict_markdown_summary(strict: dict[str, Any], checked_unit: str) -> str:
    return (
        f"- Strict task success ({strict['version']}): **{strict['task_success_rate']:.1%}** "
        f"({strict['passed_cases']}/{strict['checked_cases']} {checked_unit})"
    )


def _strict_case_rows(results: list[dict[str, Any]], version: str) -> list[str]:
    rows = [
        "", "## Strict task outcomes", "",
        f"| Case | Overall ({LEGACY_SCORING_VERSION}) | Perfect case | Task success ({version}) |",
        "|---|---:|---|---|",
    ]
    for item in results:
        score = item["score"]
        strict = score.get("strict")
        if strict:
            perfect = "Pass" if score["success"] else "Fail"
            task = "Pass" if strict["success"] else "Fail"
            rows.append(f"| `{item['id']}` | {score['overall']:.1%} | {perfect} | {task} |")
    return rows
