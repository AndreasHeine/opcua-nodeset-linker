"""The benchmark script is CI's regression guard, so its contract is tested here.

The job runs the committed demo fixture pair, which stays out of the unit suite; these tests run
the same script on the small test fixtures and check the budget and the machine-readable summary.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from scripts.benchmark_diff import main
from tests.conftest import DATA

CI_WORKFLOW = Path(__file__).resolve().parents[1] / ".github" / "workflows" / "ci.yml"


class TestBudget:
    def test_a_generous_budget_passes_and_reports_within_budget(
        self, monkeypatch: pytest.MonkeyPatch, capsys
    ) -> None:
        monkeypatch.setattr(
            "sys.argv",
            [
                "benchmark_diff.py",
                str(DATA / "ua_base.xml"),
                str(DATA / "machinery.xml"),
                "--budget",
                "30",
                "--json",
            ],
        )
        main()
        summary = json.loads(capsys.readouterr().out)
        assert summary["within_budget"] is True
        assert summary["budget"] == 30
        assert summary["seconds"]["total"] > 0
        assert summary["new_nodes"] > 0

    def test_a_budget_below_the_measurement_fails_the_run(
        self, monkeypatch: pytest.MonkeyPatch, capsys
    ) -> None:
        monkeypatch.setattr(
            "sys.argv",
            [
                "benchmark_diff.py",
                str(DATA / "ua_base.xml"),
                str(DATA / "machinery.xml"),
                "--budget",
                "0.0000001",
                "--json",
            ],
        )
        with pytest.raises(SystemExit) as raised:
            main()
        assert raised.value.code == 1
        out = capsys.readouterr()
        assert "benchmark over budget" in out.err

    def test_plain_output_still_reads_as_timings(
        self, monkeypatch: pytest.MonkeyPatch, capsys
    ) -> None:
        monkeypatch.setattr(
            "sys.argv",
            [
                "benchmark_diff.py",
                str(DATA / "ua_base.xml"),
                str(DATA / "machinery.xml"),
                "--budget",
                "30",
            ],
        )
        main()
        text = capsys.readouterr().out
        assert "compare:" in text
        assert "impact:" in text
        assert "render:" in text
        assert "budget: 30.000s (within)" in text


class TestCiWiring:
    def test_the_workflow_runs_the_fixture_pair_with_a_budget(self) -> None:
        workflow = CI_WORKFLOW.read_text(encoding="utf-8")
        assert "Diff benchmark within budget" in workflow
        assert "examples/demo3/original.xml examples/demo3/modified.xml" in workflow
        assert "--budget" in workflow
        assert "--json" in workflow
        assert "diff-benchmark" in workflow  # the artifact name a reviewer downloads

    def test_the_fixture_pair_ships_in_the_repository(self) -> None:
        root = CI_WORKFLOW.resolve().parents[2]
        assert (root / "examples" / "demo3" / "original.xml").is_file()
        assert (root / "examples" / "demo3" / "modified.xml").is_file()
