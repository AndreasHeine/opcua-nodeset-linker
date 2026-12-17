"""The official-NodeSet compliance script must report failures, not success.

The script downloads megabyte-sized files, so the reliability parts are tested offline: the
schema check has to *count* failures, and what the run used has to be reported explicitly.
"""

from __future__ import annotations

import importlib.util
import sys
from io import BytesIO
from pathlib import Path
from typing import Any

import pytest
from lxml.etree import XMLSchema, parse
from tests.conftest import DATA, NODESET_SCHEMA

SCRIPT = Path(__file__).parents[1] / "scripts" / "check_official_nodesets.py"


@pytest.fixture(scope="module")
def script() -> Any:
    spec = importlib.util.spec_from_file_location("check_official_nodesets", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def broken_copy(source: Path, tmp_path: Path) -> Path:
    """A copy that loads fine but violates the schema, standing in for a bad official file."""
    copy = tmp_path / "broken.xml"
    copy.write_text(
        source.read_text(encoding="utf-8").replace("<UANodeSet", '<UANodeSet Bogus="1"', 1),
        encoding="utf-8",
    )
    return copy


def test_schema_failures_counts_a_bad_source(script, tmp_path) -> None:
    xsd = XMLSchema(parse(str(NODESET_SCHEMA)))
    assert script.schema_failures([DATA / "ua_base.xml"], xsd) == 0
    assert script.schema_failures([broken_copy(DATA / "ua_base.xml", tmp_path)], xsd) == 1
    assert script.schema_failures([DATA / "ua_base.xml", DATA / "machinery.xml"], xsd) == 0


def test_a_bad_source_cannot_pass_the_run(script, tmp_path) -> None:
    """The old script printed the failure and still exited 0; the failure must be counted."""
    xsd = XMLSchema(parse(str(NODESET_SCHEMA)))
    failures = script.schema_failures([broken_copy(DATA / "machinery.xml", tmp_path)], xsd)
    assert failures != 0


def test_run_reports_the_source_ref_and_versions(script) -> None:
    assert "{ref}" in script.BASE_URL
    assert script.BASE_URL.format(ref="1.05.05") == (
        "https://raw.githubusercontent.com/OPCFoundation/UA-Nodeset/1.05.05/"
    )
    assert script.sha256(DATA / "ua_base.xml")
    assert "http://opcfoundation.org/UA/Machinery/" in script.model_versions(DATA / "machinery.xml")
    assert "1.05.04" in script.schema_version(NODESET_SCHEMA)


def test_fetch_uses_a_separate_cache_for_each_ref(script, tmp_path, monkeypatch) -> None:
    requested: list[str] = []

    class Response(BytesIO):
        def __enter__(self) -> Response:
            return self

        def __exit__(self, *args: object) -> None:
            self.close()

    def fake_urlopen(url: str, timeout: int | None = None) -> Response:
        requested.append(url)
        return Response(url.encode("utf-8"))

    monkeypatch.setattr(script, "urlopen", fake_urlopen)

    first = script.fetch(tmp_path, "tag-a")
    assert len(requested) == len(script.OFFICIAL_FILES)
    second = script.fetch(tmp_path, "tag-b")
    assert len(requested) == 2 * len(script.OFFICIAL_FILES)
    assert set(first).isdisjoint(second)

    script.fetch(tmp_path, "tag-a")
    assert len(requested) == 2 * len(script.OFFICIAL_FILES)
    assert all(path.read_bytes().startswith(b"https://") for path in first + second)


class FakeResponse:
    """A streaming response: `read(size)` hands out chunks then EOF, like urllib does."""

    def __init__(self, payload: bytes) -> None:
        self._payload = payload
        self._offset = 0

    def __enter__(self) -> FakeResponse:
        return self

    def __exit__(self, *_exc: object) -> bool:
        return False

    def read(self, size: int | None = None) -> bytes:
        end = len(self._payload) if size is None else self._offset + size
        chunk = self._payload[self._offset : end]
        self._offset += len(chunk)
        return chunk


class InterruptedResponse:
    def __enter__(self) -> InterruptedResponse:
        return self

    def __exit__(self, *_exc: object) -> bool:
        return False

    def read(self, size: int | None = None) -> bytes:
        raise OSError("connection reset mid-stream")


def test_bad_ref_is_rejected_before_any_download(script, tmp_path, monkeypatch, capsys) -> None:
    def explode(*args, **kwargs):  # must never run
        raise AssertionError("urlopen must not be called for an invalid ref")

    monkeypatch.setattr(script, "urlopen", explode)
    for bad in ("../evil", "v1 03", "refs/main/../x", "?v=1", ""):
        monkeypatch.setattr(
            sys, "argv", ["check_official_nodesets", "--ref", bad, "--dir", str(tmp_path)]
        )
        assert script.main() == 1
        assert "invalid ref" in capsys.readouterr().out


def test_local_sources_preserve_subdirectories_and_report_missing_files(
    script, tmp_path, monkeypatch
) -> None:
    monkeypatch.setattr(script, "OFFICIAL_FILES", ["one/model.xml", "two/model.xml"])
    with pytest.raises(OSError, match="initialize the submodule"):
        script.local_sources(tmp_path)
    for name in script.OFFICIAL_FILES:
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("<UANodeSet/>", encoding="utf-8")
    assert script.local_sources(tmp_path) == [tmp_path / name for name in script.OFFICIAL_FILES]


def test_missing_local_source_fails_without_downloading(script, tmp_path, monkeypatch, capsys) -> None:
    def explode(*args, **kwargs):
        raise AssertionError("local mode must not download")

    monkeypatch.setattr(script, "fetch", explode)
    monkeypatch.setattr(
        sys, "argv", ["check_official_nodesets", "--submodule", str(tmp_path / "missing")]
    )
    assert script.main() == 1
    assert "initialize the submodule" in capsys.readouterr().out


def test_interrupted_download_leaves_no_cache_entry(script, tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(script, "urlopen", lambda url, timeout=None: InterruptedResponse())
    with pytest.raises(OSError, match=r"download of .* failed"):
        script.fetch(tmp_path, "latest")
    cache = tmp_path / script.hashlib.sha256(b"latest").hexdigest()
    leftovers = sorted(p.name for p in cache.iterdir()) if cache.exists() else []
    assert leftovers == []  # neither the target nor a .part survives an interruption


def test_oversized_download_is_capped_and_leaves_no_cache_entry(
    script, tmp_path, monkeypatch
) -> None:
    """A hostile or misconfigured remote must not be read into memory past the XML cap."""
    monkeypatch.setattr(script, "MAX_XML_BYTES", 1024)

    def endless(url: str, timeout=None):
        return FakeResponse(b"<UANodeSet/>" * 400)  # 4000 bytes, far past the cap

    monkeypatch.setattr(script, "urlopen", endless)
    with pytest.raises(OSError, match=r"exceeds the 1024 byte limit"):
        script.fetch(tmp_path, "huge")
    cache = tmp_path / script.hashlib.sha256(b"huge").hexdigest()
    leftovers = sorted(p.name for p in cache.iterdir()) if cache.exists() else []
    assert leftovers == []  # the cap fires before os.replace, so nothing is cached


def test_complete_download_lands_atomically(script, tmp_path, monkeypatch) -> None:
    captured: list[tuple[str, object]] = []

    def fake(url: str, timeout=None):
        captured.append((url, timeout))
        return FakeResponse(b"<UANodeSet/>")

    monkeypatch.setattr(script, "urlopen", fake)
    paths = script.fetch(tmp_path, "v1.03.03")
    assert len(paths) == len(script.OFFICIAL_FILES)
    for path in paths:
        assert path.read_bytes() == b"<UANodeSet/>"
        assert not path.with_name(f"{path.name}.part").exists()
    assert all(timeout == script.DOWNLOAD_TIMEOUT for _url, timeout in captured)
    # A second fetch reads from the cache instead of re-downloading.
    captured.clear()
    assert script.fetch(tmp_path, "v1.03.03") == paths
    assert captured == []
