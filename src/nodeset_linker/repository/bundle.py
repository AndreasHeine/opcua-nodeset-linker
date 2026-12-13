"""Safe file discovery for merged and namespace-split NodeSet inputs."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from nodeset_linker.utils.errors import ParseError

BUNDLE_SCHEMA_VERSION = "1.0"


def bundle_files(path: Path | str, label: str = "input") -> list[Path]:
    """Return the NodeSet documents represented by a file or split-export bundle.

    A bundle is a directory containing ``manifest.json`` or the manifest itself. Legacy
    manifests without ``schema_version`` remain readable; a declared unknown version is
    rejected so a reader does not guess at an incompatible shape. All resolved documents
    must remain inside the bundle directory, including through symlinks.
    """
    source = Path(path)
    manifest = (
        source / "manifest.json"
        if source.is_dir()
        else source if source.name == "manifest.json"
        else None
    )
    if manifest is None:
        return [source]
    if not manifest.is_file():
        raise ParseError(
            f"{label}: {source} is a directory without manifest.json — a bundle needs one"
        )
    try:
        payload: Any = json.loads(manifest.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ParseError(f"{label}: {manifest} is not valid JSON: {exc}") from exc
    except (OSError, UnicodeError) as exc:
        raise ParseError(f"{label}: cannot read bundle manifest {manifest}: {exc}") from exc

    if not isinstance(payload, dict):
        raise ParseError(f"{label}: {manifest} must contain a JSON object")
    version = payload.get("schema_version")
    if version is not None and version != BUNDLE_SCHEMA_VERSION:
        raise ParseError(
            f"{label}: unsupported bundle manifest schema_version {version!r}; "
            f"supported version is {BUNDLE_SCHEMA_VERSION!r}"
        )
    export_mode = payload.get("export_mode")
    if export_mode is not None and export_mode != "split":
        raise ParseError(
            f"{label}: {manifest} has export_mode {export_mode!r}; expected 'split'"
        )
    entries = payload.get("namespaces")
    if not isinstance(entries, list):
        raise ParseError(f"{label}: {manifest} must contain a namespaces array")

    bundle_root = manifest.parent.resolve()
    files: list[Path] = []
    seen: set[Path] = set()
    for index, entry in enumerate(entries):
        if not isinstance(entry, dict):
            raise ParseError(f"{label}: namespace entry {index} in {manifest} must be an object")
        raw = entry.get("output_file")
        if not isinstance(raw, str) or not raw.strip():
            raise ParseError(
                f"{label}: namespace entry {index} in {manifest} needs a non-empty output_file"
            )
        candidate = (manifest.parent / raw).resolve()
        try:
            candidate.relative_to(bundle_root)
        except ValueError as exc:
            raise ParseError(
                f"{label}: {manifest} names {raw!r}, which lies outside the bundle "
                "directory — manifest entries must stay inside the bundle"
            ) from exc
        if candidate in seen:
            raise ParseError(f"{label}: {manifest} lists {raw!r} more than once")
        seen.add(candidate)
        files.append(candidate)

    if not files:
        raise ParseError(f"{label}: {manifest} lists no namespace files")
    missing = [str(file) for file in files if not file.is_file()]
    if missing:
        names = ", ".join(missing)
        raise ParseError(f"{label}: {manifest} names files that are not there: {names}")
    return files
