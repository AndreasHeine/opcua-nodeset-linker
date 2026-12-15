"""The container image is the deployment surface, so its build contract is checked here.

Building the image is a CI step; the unit suite asserts the properties a consumer relies on —
runtime dependencies only, non-root, UTF-8 output, the CLI as entrypoint — and that CI actually
builds and runs it.
"""

from __future__ import annotations

from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
DOCKERFILE = REPO_ROOT / "Dockerfile"
DOCKER_IGNORE = REPO_ROOT / ".dockerignore"


def dockerfile() -> str:
    return DOCKERFILE.read_text(encoding="utf-8")


class TestImageBuild:
    def test_the_image_ships_runtime_dependencies_only(self) -> None:
        text = dockerfile()
        assert 'COPY pyproject.toml README.md LICENSE ./' in text
        assert "COPY src ./src" in text
        assert "python -m pip install --no-cache-dir --prefix /install" in text
        assert "--root" not in text, "--root prefixes the tree and hides the console script"
        assert "[dev]" not in text, "the suite must not enter the image"
        assert not any(f"COPY {name}" in text for name in ("tests", "examples", "scratch"))

    def test_the_build_context_excludes_the_suite(self) -> None:
        ignored = DOCKER_IGNORE.read_text(encoding="utf-8").splitlines()
        for name in ("tests", "examples", ".venv", "scratch", "misc", "out"):
            assert name in ignored, f"{name} must not enter the build context"

    def test_the_image_runs_as_a_non_root_user(self) -> None:
        text = dockerfile()
        assert "USER linker" in text
        assert text.index("USER linker") > text.index("WORKDIR /work")

    def test_output_encoding_is_utf8_and_flushed(self) -> None:
        """Rich prints `→` and box-drawing glyphs; a POSIX locale would raise UnicodeEncodeError."""
        text = dockerfile()
        assert "PYTHONIOENCODING=utf-8" in text
        assert "PYTHONUNBUFFERED=1" in text

    def test_the_entrypoint_is_the_cli_itself(self) -> None:
        text = dockerfile()
        assert 'ENTRYPOINT ["nodeset-linker"]' in text
        assert "CMD [\"--help\"]" in text
