"""Regenerate the committed demo3/demo4 diff reports from the current CLI."""

from __future__ import annotations

import os
from pathlib import Path

from click.testing import CliRunner

from nodeset_linker.cli.main import main as cli

REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
DEMOS = ("demo3", "demo4")


def generate_demo_reports(
    *, repo_root: Path = REPOSITORY_ROOT, output_root: Path | None = None
) -> None:
    """Regenerate demo Markdown and JSON reports, writing only beneath ``output_root``.

    Inputs are passed to the CLI using stable repository-relative paths so the reports do not
    embed machine-specific absolute paths. The working directory is restored even if generation
    fails. Tests may point ``output_root`` at a temporary directory to check freshness safely.
    """
    root = repo_root.resolve()
    destination = (output_root or root / "examples").resolve()
    runner = CliRunner()
    original_directory = Path.cwd()
    try:
        os.chdir(root)
        for demo in DEMOS:
            source = Path("examples") / demo
            for report_format, extension in (("markdown", "md"), ("json", "json")):
                output = destination / demo / f"diff.{extension}"
                result = runner.invoke(
                    cli,
                    [
                        "diff",
                        (source / "original.xml").as_posix(),
                        (source / "modified.xml").as_posix(),
                        "--impact",
                        f"--{report_format}",
                        "--output",
                        output.as_posix(),
                    ],
                )
                if result.exit_code != 0:
                    raise RuntimeError(
                        f"could not regenerate {demo}/diff.{extension} "
                        f"(exit {result.exit_code}):\n{result.output}"
                    )
    finally:
        os.chdir(original_directory)


def main() -> None:
    """Regenerate reports in the repository's examples directories."""
    generate_demo_reports()
    print("Regenerated demo3 and demo4 diff.md/diff.json")


if __name__ == "__main__":
    main()
