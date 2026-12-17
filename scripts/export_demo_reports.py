"""Render the public demo's downloadable reports from the README quickstart."""

from __future__ import annotations

import argparse
import tempfile
from pathlib import Path

from typer.testing import CliRunner

from llm_eval_control_plane.adapters.reports import ReportFormat
from llm_eval_control_plane.cli import app

_REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
_EXAMPLES = _REPOSITORY_ROOT / "examples"
DEFAULT_OUTPUT = _REPOSITORY_ROOT / "dashboard" / "public" / "reports"
REPORT_FILES: dict[ReportFormat, str] = {
    ReportFormat.JSON: "quickstart-release-decision.json",
    ReportFormat.MARKDOWN: "quickstart-release-decision.md",
    ReportFormat.JUNIT: "quickstart-release-decision.xml",
}


def _invoke(runner: CliRunner, *arguments: str, expected_exit: int = 0) -> None:
    result = runner.invoke(app, list(arguments))
    if result.exit_code != expected_exit:
        raise RuntimeError(
            f"llm-eval {' '.join(arguments[:2])} exited {result.exit_code}, "
            f"expected {expected_exit}: {result.output.strip()}"
        )


def rendered_reports() -> dict[str, bytes]:
    """Run the quickstart in a scratch store and return each report's bytes."""
    runner = CliRunner()
    dataset = str(_EXAMPLES / "release-gate-40.jsonl")
    with tempfile.TemporaryDirectory(prefix="llm-eval-demo-reports-") as scratch:
        root = Path(scratch)
        store = str(root / "store")
        suite = str(root / "release-suite-v1.json")
        _invoke(
            runner,
            "suite",
            "build",
            str(_EXAMPLES / "release-suite.json"),
            dataset,
            "--output",
            suite,
        )
        for run_id, revision, overrides in (
            ("suite-baseline", "1", ()),
            (
                "suite-candidate",
                "2",
                (
                    "--scenario-overrides",
                    str(_EXAMPLES / "release-regression-overrides.json"),
                ),
            ),
        ):
            _invoke(
                runner,
                "suite",
                "run",
                suite,
                dataset,
                "--run-id",
                run_id,
                "--target-name",
                "fake/release",
                "--target-revision",
                revision,
                "--store",
                store,
                *overrides,
            )
        reports: dict[str, bytes] = {}
        for report_format, name in REPORT_FILES.items():
            output = root / name
            # Exit code 1 is the quickstart's intentionally blocked release.
            _invoke(
                runner,
                "suite",
                "compare",
                suite,
                dataset,
                "--baseline-run",
                "suite-baseline",
                "--candidate-run",
                "suite-candidate",
                "--store",
                store,
                "--format",
                report_format.value,
                "--output",
                str(output),
                expected_exit=1,
            )
            reports[name] = output.read_bytes()
        return reports


def stale_reports(directory: Path = DEFAULT_OUTPUT) -> list[str]:
    """Return report names whose committed bytes differ from a fresh render."""
    stale: list[str] = []
    for name, content in rendered_reports().items():
        try:
            current = (directory / name).read_bytes()
        except OSError:
            current = None
        if current != content:
            stale.append(name)
    return stale


def write_reports(directory: Path = DEFAULT_OUTPUT) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    for name, content in rendered_reports().items():
        (directory / name).write_bytes(content)


def main(arguments: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Render the public demo's quickstart release reports.",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="fail when the committed reports differ from a fresh quickstart run",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=DEFAULT_OUTPUT,
        help=argparse.SUPPRESS,
    )
    options = parser.parse_args(arguments)
    output: Path = options.output
    if options.check:
        stale = stale_reports(output)
        if not stale:
            print("Demo reports are current")
            return 0
        print(
            f"Demo reports are out of date ({', '.join(stale)}); "
            "run scripts/export_demo_reports.py"
        )
        return 1
    write_reports(output)
    print("Exported dashboard/public/reports")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
