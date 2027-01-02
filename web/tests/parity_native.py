"""Native side of the browser-vs-Pyodide parity check.

Runs the identical engine sequence `web/scripts/poc-run.mjs` runs inside Pyodide — same
fixtures, same config, same operations — against the installed (CPython, native lxml)
build, and prints the same JSON payload shape so `web/tests/parity.mjs` can diff them
byte for byte where the output is deterministic, and compare the remaining semantic
facts structurally.
"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import lxml.etree

import nodeset_linker
from nodeset_linker.config import LinkerConfig
from nodeset_linker.exporter import export
from nodeset_linker.pipeline import LinkerPipeline
from nodeset_linker.utils.schema import validate_nodeset_document

REPO = Path(__file__).resolve().parents[2]


def main() -> None:
    out_dir = Path(sys.argv[1]) if len(sys.argv) > 1 else REPO / "scratch" / "parity-native"
    out_dir.mkdir(parents=True, exist_ok=True)
    output = out_dir / "reduced.xml"

    config = LinkerConfig(
        nodesets=[
            str(REPO / "tests" / "data" / "ua_base.xml"),
            str(REPO / "tests" / "data" / "machinery.xml"),
        ],
        mode="STRICT",
        roots=["browseName=MSSControllerType", "namespaceUri=http://opcfoundation.org/UA/Machinery/"],
        external=[],
        validate_before_export=True,
    )
    result = LinkerPipeline(config).analyze()
    stats = result.statistics
    assert stats is not None
    validation = result.validation
    assert validation is not None
    explanation = result.explainer().explain("JobStateEnum")
    export(result.model, result.retained, str(output), external=result.external)
    serialized = output.read_bytes()

    try:
        validate_nodeset_document(serialized)
        schema = "ok"
    except Exception as exc:  # noqa: BLE001 - mirrored verbatim on both sides
        schema = f"refused: {type(exc).__name__}: {str(exc)[:200]}"

    external_ids = {
        node.node_id for node in result.model.iter_nodes() if node.node_id.namespace_uri in result.external
    }
    payload = {
        "engine_version": nodeset_linker.__version__,
        "python": sys.version,
        "lxml": list(lxml.etree.LXML_VERSION),
        "original": stats.original_nodes,
        "retained": stats.retained_nodes,
        "removed": stats.removed_nodes,
        "external": stats.external_nodes,
        "reduction_percent": stats.reduction_percent,
        "validation_ok": validation.ok,
        "validation_errors": [str(finding) for finding in validation.errors],
        "validation_warnings": [str(finding) for finding in validation.warnings],
        "roots": sorted(root.as_xml() for root in result.closure.roots),
        "explain": explanation.render(),
        "retained_ids": sorted(node_id.as_xml() for node_id in result.retained),
        "removed_ids": sorted(
            node_id.as_xml() for node_id in set(result.model.nodes) - result.retained - external_ids
        ),
        "export_sha256": hashlib.sha256(serialized).hexdigest(),
        "export_bytes": len(serialized),
        "schema_check": schema,
    }
    print(json.dumps(payload))


if __name__ == "__main__":
    main()
