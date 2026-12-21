"""Run every bundled demo end to end and report pass/fail.

Generated output goes to a scratch directory (default ``out/examples``), never into the
committed ``examples/`` artifacts.  Demo 3 and 4 are breaking-change demos: their gate is
expected to return exit code 1.
"""

from __future__ import annotations

import os
import shutil
from pathlib import Path

from click.testing import CliRunner

from nodeset_linker.cli.main import main as cli

REPOSITORY_ROOT = Path(__file__).resolve().parents[1]


def _run(args: list[str]) -> int:
    return CliRunner().invoke(cli, args).exit_code


def run_examples(
    *, repo_root: Path = REPOSITORY_ROOT, scratch: Path | None = None
) -> dict[str, bool]:
    """Run all demos; the result maps a step name to whether it behaved as expected."""
    root = repo_root.resolve()
    work = (scratch or root / "out" / "examples").resolve()
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True)
    results: dict[str, bool] = {}
    previous = Path.cwd()
    try:
        os.chdir(root)
        results["demo1 link"] = _run(
            ["link", "examples/demo1/config.yaml", "-o", (work / "demo1.xml").as_posix()]
        ) == 0
        results["demo2 split link"] = _run(
            ["link", "examples/demo2/config.yaml", "-o", (work / "demo2").as_posix()]
        ) == 0
        for demo in ("demo3", "demo4"):
            original = work / f"{demo}-original.xml"
            modified = work / f"{demo}-modified.xml"
            results[f"{demo} link original"] = _run(
                ["link", f"examples/{demo}/config_original.yaml", "-o", original.as_posix()]
            ) == 0
            if demo == "demo3":
                # The fixture deliberately changes ProductInstanceUri from String to Double
                # without changing its String Value. Semantic validation must refuse this
                # invalid NodeSet; use the committed historical output for the diff example.
                rejected = _run(
                    [
                        "link",
                        f"examples/{demo}/config_modified.yaml",
                        "-o",
                        modified.as_posix(),
                    ]
                )
                results[f"{demo} link modified"] = rejected == 1 and not modified.exists()
                modified = root / "examples" / demo / "modified.xml"
            else:
                results[f"{demo} link modified"] = _run(
                    ["link", f"examples/{demo}/config_modified.yaml", "-o", modified.as_posix()]
                ) == 0
            results[f"{demo} diff"] = _run(
                ["diff", original.as_posix(), modified.as_posix(), "--impact"]
            ) == 0
            results[f"{demo} breaking gate (expects exit 1)"] = _run(
                ["diff", original.as_posix(), modified.as_posix(), "--fail-on-breaking"]
            ) == 1
    finally:
        os.chdir(previous)
    return results


def main() -> int:
    results = run_examples()
    for name, ok in results.items():
        print(f"{'PASS' if ok else 'FAIL'}  {name}")
    return 0 if all(results.values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
