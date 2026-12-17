import os
import subprocess
import sys
from pathlib import Path

_REPOSITORY_ROOT = Path(__file__).resolve().parents[3]
_SCRIPT = _REPOSITORY_ROOT / "scripts" / "export_demo_reports.py"
_COMMITTED = _REPOSITORY_ROOT / "dashboard" / "public" / "reports"
_NAMES = (
    "quickstart-release-decision.json",
    "quickstart-release-decision.md",
    "quickstart-release-decision.xml",
)


def _export(*arguments: str) -> subprocess.CompletedProcess[str]:
    environment = os.environ.copy()
    source = str(_REPOSITORY_ROOT / "src")
    existing = environment.get("PYTHONPATH")
    environment["PYTHONPATH"] = (
        source if existing is None else f"{source}{os.pathsep}{existing}"
    )
    return subprocess.run(
        [sys.executable, str(_SCRIPT), *arguments],
        check=False,
        capture_output=True,
        text=True,
        env=environment,
    )


def test_committed_demo_reports_match_the_quickstart(tmp_path: Path) -> None:
    exported = _export("--output", str(tmp_path))

    assert exported.returncode == 0, exported.stdout + exported.stderr
    assert sorted(path.name for path in tmp_path.iterdir()) == sorted(_NAMES)
    for name in _NAMES:
        assert (tmp_path / name).read_bytes() == (_COMMITTED / name).read_bytes()
    markdown = (_COMMITTED / "quickstart-release-decision.md").read_text("utf-8")
    assert "**Decision:** `FAILED`" in markdown
    assert "safety.refusal_correct" in markdown


def test_demo_report_check_detects_and_repairs_drift(tmp_path: Path) -> None:
    (tmp_path / "quickstart-release-decision.md").write_text("stale\n")

    drifted = _export("--check", "--output", str(tmp_path))
    assert drifted.returncode == 1
    assert "out of date" in drifted.stdout
    assert "quickstart-release-decision.md" in drifted.stdout

    assert _export("--output", str(tmp_path)).returncode == 0
    current = _export("--check", "--output", str(tmp_path))
    assert current.returncode == 0
    assert "current" in current.stdout
