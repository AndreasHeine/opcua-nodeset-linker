"""The container image is the deployment surface, so its contract is checked as text.

Building the image is a CI step; the unit suite only asserts the properties a consumer relies on:
runtime dependencies only, non-root, UTF-8 output, the CLI as entrypoint, and the memory profile
the docs promise.
"""

from __future__ import annotations

from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
DOCKERFILE = REPO_ROOT / "Dockerfile"
DOCKER_IGNORE = REPO_ROOT / ".dockerignore"
CI_WORKFLOW = REPO_ROOT / ".github" / "workflows" / "ci.yml"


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


class TestJobContract:
    def test_the_docs_state_the_one_shot_contract(self) -> None:
        guide = (REPO_ROOT / "docs" / "usage-guide.md").read_text(encoding="utf-8")
        assert "## Running as a one-shot container job" in guide
        assert "docker run --rm -v" in guide
        assert "--exit-codes-v2" in guide
        assert "byte-identical" in guide

    def test_the_docs_state_the_memory_profile_to_size_a_container(self) -> None:
        guide = (REPO_ROOT / "docs" / "usage-guide.md").read_text(encoding="utf-8")
        assert "64 MiB is refused" in guide
        assert "--stream" in guide
        assert "--memory-swap" in guide
        assert "MAX_XML_BYTES" in guide

    def test_the_architecture_documents_the_deployment_layer(self) -> None:
        architecture = (REPO_ROOT / "docs" / "architecture.md").read_text(encoding="utf-8")
        assert "## Deployment" in architecture
        assert "ENTRYPOINT" in architecture
        assert "iter_root_children" in architecture

    def test_ci_builds_the_image_and_runs_the_cli(self) -> None:
        workflow = CI_WORKFLOW.read_text(encoding="utf-8")
        assert "Container image builds and runs" in workflow
        assert "docker build -t nodeset-linker ." in workflow
        assert "docker run --rm nodeset-linker --version" in workflow
        assert "--json --stream" in workflow
