"""The bundled demos must keep working, and must not touch committed artifacts."""

from __future__ import annotations

from pathlib import Path

from scripts.run_examples import run_examples

REPO_ROOT = Path(__file__).resolve().parents[1]


def test_all_demos_run_and_leave_committed_artifacts_alone(tmp_path: Path) -> None:
    watched = [REPO_ROOT / "examples" / "demo1" / "reduced.xml"]
    before = [path.read_bytes() for path in watched]

    results = run_examples(repo_root=REPO_ROOT, scratch=tmp_path / "work")

    assert results
    failed = [name for name, ok in results.items() if not ok]
    assert not failed, failed
    assert [path.read_bytes() for path in watched] == before
