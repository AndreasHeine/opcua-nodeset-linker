"""Committed demo diff reports must be reproducible from the CLI."""

from __future__ import annotations

from pathlib import Path

from scripts.regenerate_demo_reports import generate_demo_reports

REPO_ROOT = Path(__file__).resolve().parents[1]
DEMO_NAMES = ("demo3", "demo4")
REPORT_NAMES = ("diff.md", "diff.json")


def test_committed_demo_reports_match_the_current_diff_engine(tmp_path: Path) -> None:
    generated = tmp_path / "examples"
    generate_demo_reports(repo_root=REPO_ROOT, output_root=generated)

    for demo in DEMO_NAMES:
        for report in REPORT_NAMES:
            committed = REPO_ROOT / "examples" / demo / report
            actual = generated / demo / report
            assert b"\r\n" not in actual.read_bytes(), f"{actual} uses CRLF"
            assert actual.read_bytes() == committed.read_bytes(), (
                f"{committed.relative_to(REPO_ROOT)} is stale; run "
                "python scripts/regenerate_demo_reports.py"
            )
