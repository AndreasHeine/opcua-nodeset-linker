"""Namespace-owned documents for one validated retained semantic graph."""

from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory

from nodeset_linker.exporter.nodeset import NodeSetExporter
from nodeset_linker.models.identifiers import ExpandedNodeId
from nodeset_linker.models.namespace import alias_from_uri
from nodeset_linker.repository.model import SemanticModel, subset_model
from nodeset_linker.utils.errors import ExportError
from nodeset_linker.validator.semantic import SemanticValidator

_RESERVED_NAMES = {
    "CON", "PRN", "AUX", "NUL",
    *(f"COM{number}" for number in range(1, 10)),
    *(f"LPT{number}" for number in range(1, 10)),
}

#: Version of `manifest.json`.  Keys are additive only; a reader that sees a key it does not
#: know ignores it, and this tells it when the shape grew.
MANIFEST_SCHEMA_VERSION = "1.0"


def split_output_files(
    model: SemanticModel, retained: set[ExpandedNodeId]
) -> dict[str, str]:
    """Map owned namespace URIs to deterministic, Windows-safe relative filenames."""
    missing = retained - model.nodes.keys()
    if missing:
        raise ExportError(f"retained node not found in model: {min(map(str, missing))}")
    bases: dict[str, str] = {}
    for uri in sorted({node_id.namespace for node_id in retained}):
        base = re.sub(r"[^A-Za-z0-9._-]+", "_", alias_from_uri(uri) or "namespace")
        base = base[:80].strip(".") or "namespace"
        if base.split(".")[0].upper() in _RESERVED_NAMES:
            base = f"_{base}"
        bases[uri] = base
    counts = Counter(base.casefold() for base in bases.values())
    occupied = {f"{base}.xml".casefold() for base in bases.values()}
    files: dict[str, str] = {}
    for uri, base in bases.items():
        name = f"{base}.xml"
        if counts[base.casefold()] > 1:
            suffix = hashlib.sha256(uri.encode("utf-8")).hexdigest()[:12]
            name = f"{base}-{suffix}.xml"
            number = 2
            while name.casefold() in occupied:
                name = f"{base}-{suffix}-{number}.xml"
                number += 1
        occupied.add(name.casefold())
        files[uri] = name
    return files


def _manifest_entry(model: SemanticModel, uri: str, filename: str) -> dict[str, str]:
    """What this bundle publishes under one namespace URI.

    The release metadata belongs in the bundle (§11.1): the next release reads it back as its
    baseline and can tell whether this URI was already published (§11.3).
    """
    entry = {"uri": uri, "output_file": filename}
    namespace = model.namespaces.get(uri)
    if namespace is not None:
        for key, value in (
            ("alias", namespace.alias),
            ("version", namespace.version),
            ("publication_date", namespace.publication_date),
            ("model_version", namespace.model_version),
            ("xml_schema_uri", namespace.xml_schema_uri),
        ):
            if value:
                entry[key] = value
    return entry


def export_split(
    model: SemanticModel,
    keep: set[ExpandedNodeId],
    directory: Path | str,
    *,
    validate: bool = True,
    mark_namespace_subsets: bool = True,
    external: frozenset[str] = frozenset(),
) -> dict[str, Path]:
    """Validate the bundle, then publish namespace files and a manifest together.

    The destination must be absent or empty. Serialization happens in a temporary sibling
    directory so a failed build cannot leave a partial bundle or a success-shaped manifest.
    """
    shipped = {node_id for node_id in keep if node_id.namespace not in external}
    files = split_output_files(model, shipped)
    if validate:
        report = SemanticValidator(
            subset_model(model, shipped, external), source=model, external=external
        ).validate()
        if not report.ok:
            raise ExportError(f"export blocked: {report.summary()}", findings=report)
    out = Path(directory)
    try:
        if out.is_symlink():
            raise ExportError(
                f"split export refuses symbolic-link destination: {out}; "
                "choose an absent or empty regular directory, for example out/demo"
            )
        if out.exists() and not out.is_dir():
            raise ExportError(
                f"split export destination is not a directory: {out}; "
                "choose an absent or empty directory, for example out/demo"
            )
        if out.exists():
            entries = list(out.iterdir())
            if entries:
                count = len(entries)
                noun = "entry" if count == 1 else "entries"
                raise ExportError(
                    f"split export destination is not empty: {out} has {count} existing {noun}; "
                    "choose an absent or empty directory, for example out/demo"
                )
        out.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(prefix=".nodeset-linker-", dir=out.parent) as temporary:
            bundle = Path(temporary) / "bundle"
            bundle.mkdir()
            for uri, filename in files.items():
                exporter = NodeSetExporter(
                    model,
                    shipped,
                    mark_namespace_subsets=mark_namespace_subsets,
                    external=external,
                    document_namespace=uri,
                )
                document = exporter.build_document()
                if exporter.dropped:
                    raise ExportError(
                        "export blocked: identifiers cannot be written: "
                        + "; ".join(exporter.dropped)
                    )
                if exporter.omitted:
                    raise ExportError(
                        "export blocked: class-illegal attributes would be omitted: "
                        + "; ".join(exporter.omitted)
                    )
                exporter.write(bundle / filename, document)
            manifest = {
                "schema_version": MANIFEST_SCHEMA_VERSION,
                "export_mode": "split",
                "namespaces": [
                    _manifest_entry(model, uri, filename) for uri, filename in files.items()
                ],
                "dependencies": model.namespace_dependencies(shipped),
                "external_models": sorted(external),
            }
            (bundle / "manifest.json").write_text(
                json.dumps(manifest, indent=2) + "\n", encoding="utf-8"
            )
            if out.exists():
                out.rmdir()
            bundle.rename(out)
    except OSError as exc:
        raise ExportError(f"could not write split export to {out}: {exc}") from exc
    return {uri: out / filename for uri, filename in files.items()}
