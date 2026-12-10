from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any

from .adapters import OpenAICompatibleAdapter
from .dataset import DatasetError, dataset_summary, load_cases, load_catalog
from .probe import ProbeConfig, probe_endpoint, render_probe_markdown
from .report import render_console_summary, render_markdown
from .rescore import read_run, rescore_run
from .runner import BenchmarkRunner, RunConfig, aggregate_runs, write_run


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="smab",
        description="Measure where small tool-using models fail as task entropy rises.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    validate = subparsers.add_parser("validate", help="Validate dataset and print its composition")
    _add_dataset_arguments(validate)

    run = subparsers.add_parser("run", help="Run cases against an OpenAI-compatible endpoint")
    _add_dataset_arguments(run)
    run.add_argument("--model", required=True, help="Model id exposed by the endpoint")
    run.add_argument("--base-url", default="http://127.0.0.1:8000/v1")
    run.add_argument("--api-key-env", default="SMAB_API_KEY")
    run.add_argument("--tool-format", choices=("native", "json"), default="native")
    run.add_argument("--schema-variant", choices=("original", "shuffled", "aliased"), default="original")
    run.add_argument("--temperature", type=float, default=0.0)
    run.add_argument("--max-tokens", type=int, default=512)
    run.add_argument("--timeout", type=float, default=120.0)
    run.add_argument("--seed", type=int, default=0)
    run.add_argument("--repeats", type=int, default=1, help="Repeat an identical run and report mean/stddev")
    run.add_argument("--extra-body", help="JSON object merged into each endpoint request")
    run.add_argument(
        "--system-prompt-file",
        help="UTF-8 file replacing the default task policy; decoded prompt saved in run metadata",
    )
    run.add_argument("--output", default="runs/latest.json")
    run.add_argument("--report", help="Optional Markdown report path")

    report = subparsers.add_parser("report", help="Render a Markdown report from a recorded run")
    report.add_argument("run_file")
    report.add_argument("--output")

    rescore = subparsers.add_parser("rescore", help="Score recorded traces offline and keep legacy scores")
    rescore.add_argument("run_file", help="Recorded JSON or gzip-compressed JSON run")
    rescore.add_argument("--dataset", default="datasets/core.jsonl")
    rescore.add_argument("--tools", default="datasets/tools.json")
    rescore.add_argument("--output", help="Optional output path for the rescored JSON run")
    rescore.add_argument("--report", help="Optional Markdown report path")

    probe = subparsers.add_parser(
        "probe",
        help="Probe an OpenAI-compatible endpoint for framework/tool-calling capabilities",
    )
    probe.add_argument("--model", required=True, help="Model id exposed by the endpoint")
    probe.add_argument("--base-url", default="http://127.0.0.1:8000/v1")
    probe.add_argument("--api-key-env", default="SMAB_API_KEY")
    probe.add_argument("--timeout", type=float, default=60.0)
    probe.add_argument("--extra-body", help="JSON object with shared endpoint decoding parameters")
    probe.add_argument("--output", default="runs/probe.json")
    probe.add_argument("--report", help="Optional Markdown report path")
    return parser


def _add_dataset_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--dataset", default="datasets/core.jsonl")
    parser.add_argument("--tools", default="datasets/tools.json")
    parser.add_argument("--split")
    parser.add_argument("--category", action="append", dest="categories")
    parser.add_argument("--case-id", action="append", dest="case_ids")


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.command == "report":
            return _report(args)
        if args.command == "probe":
            return _probe(args)
        if args.command == "rescore":
            return _rescore(args)
        catalog = load_catalog(args.tools)
        cases = load_cases(
            args.dataset,
            catalog,
            split=args.split,
            categories=set(args.categories) if args.categories else None,
            case_ids=set(args.case_ids) if args.case_ids else None,
        )
        if args.command == "validate":
            print(json.dumps(dataset_summary(cases), ensure_ascii=False, indent=2))
            return 0
        return _run(args, cases)
    except (DatasetError, ValueError, OSError, json.JSONDecodeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


def _run(args: argparse.Namespace, cases: list[Any]) -> int:
    if args.repeats < 1:
        raise ValueError("--repeats must be at least 1")
    extra_body = _parse_extra_body(args.extra_body)
    prompt_options: dict[str, str] = {}
    if args.system_prompt_file:
        system_prompt = Path(args.system_prompt_file).read_text(encoding="utf-8")
        if not system_prompt.strip():
            raise ValueError("--system-prompt-file must contain a nonempty UTF-8 prompt")
        prompt_options["system_prompt"] = system_prompt
    api_key = os.environ.get(args.api_key_env)
    adapter = OpenAICompatibleAdapter(
        base_url=args.base_url,
        model=args.model,
        api_key=api_key,
        tool_format=args.tool_format,
        temperature=args.temperature,
        max_tokens=args.max_tokens,
        timeout=args.timeout,
        extra_body=extra_body,
    )
    runs = []
    for repeat_index in range(1, args.repeats + 1):
        config = RunConfig(
            model=args.model,
            tool_format=args.tool_format,
            schema_variant=args.schema_variant,
            seed=args.seed,
            repeat_index=repeat_index,
            **prompt_options,
        )
        runs.append(BenchmarkRunner(adapter, config).run(cases))
    result = runs[0] if args.repeats == 1 else aggregate_runs(runs)
    write_run(result, args.output)
    if args.report:
        report_path = Path(args.report)
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(render_markdown(result), encoding="utf-8")
    print(render_console_summary(result))
    print(f"run_file={args.output}")
    if args.report:
        print(f"report_file={args.report}")
    return 0


def _report(args: argparse.Namespace) -> int:
    run = read_run(args.run_file)
    report = render_markdown(run)
    if args.output:
        output = Path(args.output)
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(report, encoding="utf-8")
        print(f"report_file={output}")
    else:
        print(report, end="")
    return 0


def _rescore(args: argparse.Namespace) -> int:
    paths = [Path(path).resolve() for path in (args.run_file, args.output, args.report) if path]
    if len(paths) != len(set(paths)):
        raise ValueError("recorded run, rescored JSON, and Markdown report must use distinct paths")
    if args.output and Path(args.output).suffix == ".gz":
        raise ValueError("--output writes uncompressed JSON and cannot use a .gz suffix")

    cases = load_cases(args.dataset, load_catalog(args.tools))
    run = rescore_run(read_run(args.run_file), cases)
    print(render_console_summary(run))
    if "strict" not in run["summary"]:
        print("No recorded cases were eligible for strict task scoring.")
    if args.output:
        write_run(run, args.output)
        print(f"run_file={args.output}")
    if args.report:
        output = Path(args.report)
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(render_markdown(run), encoding="utf-8")
        print(f"report_file={args.report}")
    return 0


def _probe(args: argparse.Namespace) -> int:
    api_key = os.environ.get(args.api_key_env)
    config = ProbeConfig(
        base_url=args.base_url,
        model=args.model,
        api_key=api_key,
        timeout=args.timeout,
        extra_body=_parse_extra_body(args.extra_body) or {},
    )
    report = probe_endpoint(config)
    write_run(report, args.output)
    if args.report:
        report_path = Path(args.report)
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(render_probe_markdown(report), encoding="utf-8")
    summary = report["summary"]
    print(
        f"probe: {summary['ok']} ok / {summary['unsupported']} unsupported / {summary['error']} error"
    )
    print(f"recommended_tool_format={summary['recommended_tool_format']}")
    dialect = summary["constrained_decoding"]["dialect"]
    print(f"constrained_decoding={dialect or 'none detected'}")
    print(f"run_file={args.output}")
    if args.report:
        print(f"report_file={args.report}")
    return 0


def _parse_extra_body(value: str | None) -> dict[str, Any] | None:
    if value is None:
        return None
    parsed = json.loads(value)
    if not isinstance(parsed, dict):
        raise ValueError("--extra-body must be a JSON object")
    return parsed


if __name__ == "__main__":
    raise SystemExit(main())
