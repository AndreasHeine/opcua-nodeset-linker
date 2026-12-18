"""Manual benchmark: generate deterministic synthetic NodeSets and time native runs.

Not a test and never in CI.  The fixtures are generated deterministically so the Pyodide
benchmark (`web/scripts/bench.mjs`) measures the *same* bytes on the same engine, and the
numbers the browser report quotes are measured rather than estimated.  Fixtures and the
JSON report are written under ``scratch/`` (git-ignored).

Usage::

    .venv\\Scripts\\python.exe scripts/benchmark_nodesets.py --sizes 1000,10000,50000,100000
"""

from __future__ import annotations

import argparse
import json
import time
import tracemalloc
from pathlib import Path
from typing import Any

from nodeset_linker.config import LinkerConfig
from nodeset_linker.exporter import export
from nodeset_linker.pipeline import LinkerPipeline
from nodeset_linker.ports import NodeSetSource
from nodeset_linker.utils.schema import validate_nodeset_document

REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
NAMESPACE_URI = "http://bench.local/ua/"
ROOT_BROWSE_NAME = "BenchRootType"
DEFAULT_SIZES = (1_000, 10_000, 50_000, 100_000)
_HEADER = """<?xml version="1.0" encoding="utf-8"?>
<UANodeSet xmlns="http://opcfoundation.org/UA/2011/03/UANodeSet.xsd">
  <NamespaceUris>
    <Uri>{namespace}</Uri>
  </NamespaceUris>
  <Models>
    <Model ModelUri="{namespace}"
          XmlSchemaUri="http://opcfoundation.org/UA/2008/02/Types.xsd"
          Version="1.00.01"
          PublicationDate="2026-01-01T00:00:00Z"
          ModelVersion="1.0.1" />
  </Models>
  <Aliases>
    <Alias Alias="Int32">i=6</Alias>
    <Alias Alias="String">i=12</Alias>
    <Alias Alias="HasSubtype">i=45</Alias>
    <Alias Alias="HasProperty">i=46</Alias>
    <Alias Alias="HasComponent">i=47</Alias>
  </Aliases>
"""


def kind(index: int) -> str:
    """The node class for an identifier: types subtype, methods and variables attach."""
    if index == 1 or index % 4 == 1:
        return "ObjectType"
    return "Method" if index % 4 == 3 else "Variable"


def _type_id(index: int) -> str:
    """The nearest type identifier at or below ``index`` (identifier 1 is always a type)."""
    return f"nsu={NAMESPACE_URI};i={((index - 1) // 4) * 4 + 1}"


def _extra_attributes(index: int) -> str:
    if index == 1:
        return ' ReleaseStatus="Released"'
    return ' DataType="i=24" ValueRank="-1"' if kind(index) == "Variable" else ""


def _reference_block(relation: str, *, forward: bool, parent: str) -> str:
    """A single parent reference, wrapped so generated lines stay readable."""
    flag = ' IsForward="false"' if not forward else ""
    return (
        f'    <References>\n      <Reference ReferenceType="{relation}"{flag}>\n'
        f"        {parent}\n      </Reference>\n    </References>\n"
    )


def generate_nodeset(path: Path, node_count: int, *, variant: bool = False) -> Path:
    """Write a deterministic, schema-valid NodeSet with exactly ``node_count`` nodes.

    References are spelled like real nodesets: a derived type names its base with a
    reversed ``HasSubtype``, and properties/components are organized forward from their
    parent.  Identifiers form a balanced hierarchy (parent ``i // 2`` rounded down to a
    type).  ``variant=True`` produces the second revision used by the diff benchmark: it
    drops every tenth node, renames every seventh node and appends one new node.
    """
    children: dict[str, list[tuple[str, int]]] = {}
    own_subtype: dict[str, str] = {_node_id(1): "i=58"}
    for index in range(2, node_count + 1):
        if variant and index % 10 == 9:
            continue
        class_name = kind(index)
        if class_name == "ObjectType":
            # Real nodesets spell a derived type's base as a reversed HasSubtype.
            own_subtype[_node_id(index)] = _type_id(index // 2)
            continue
        relation = "HasComponent" if class_name == "Method" else "HasProperty"
        children.setdefault(_parent_id(index), []).append((relation, index))
    if variant:
        children.setdefault(_type_id(node_count), []).append(("HasProperty", node_count + 1))

    parts = [_HEADER.format(namespace=NAMESPACE_URI)]
    for index in range(1, node_count + 1):
        if variant and index % 10 == 9:
            continue
        suffix = "_v2" if variant and index % 7 == 3 else ""
        class_name = kind(index)
        name = ROOT_BROWSE_NAME if index == 1 else f"BenchNode{index}{suffix}"
        attributes = (
            f'NodeId="{_node_id(index)}" BrowseName="{name}" '
            f'SymbolicName="{name}"{_extra_attributes(index)}'
        )
        node_id = f"nsu={NAMESPACE_URI};i={index}"
        parts.append(f"  <UA{class_name} {attributes}>\n")
        parts.append(f"    <DisplayName>{name}</DisplayName>\n")
        parts.append(_reference_block(node_id, children, own_subtype))
        parts.append(f"  </UA{class_name}>\n")
    if variant:
        parts.append(f'  <UAVariable NodeId="nsu={NAMESPACE_URI};i={node_count + 1}"\n')
        parts.append('    BrowseName="BenchAdded" SymbolicName="BenchAdded" DataType="i=12">\n')
        parts.append("    <DisplayName>BenchAdded</DisplayName>\n")
        parts.append("    <References />\n")
        parts.append("  </UAVariable>\n")
    parts.append("</UANodeSet>\n")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(parts), encoding="utf-8")
    return path


def _parent_id(index: int) -> str:
    """The parent of a node: the base type for the root, a type otherwise."""
    return "i=58" if index == 1 else _type_id(index // 2)


def _node_id(index: int) -> str:
    return f"nsu={NAMESPACE_URI};i={index}"


def _reference_block(
    node_id: str,
    children: dict[str, list[tuple[str, int]]],
    own_subtype: dict[str, str],
) -> str:
    """The node's own reversed HasSubtype plus the properties/components it organizes."""
    lines = ["    <References>\n"]
    base = own_subtype.get(node_id)
    if base is not None:
        lines.append(
            '      <Reference ReferenceType="HasSubtype" IsForward="false">\n'
            f"        {base}\n      </Reference>\n"
        )
    for relation, child in children.get(node_id, []):
        lines.append(f'      <Reference ReferenceType="{relation}">\n')
        lines.append(f"        {_node_id(child)}\n")
        lines.append("      </Reference>\n")
    lines.append("    </References>\n")
    return "".join(lines)


def _benchmark(size: int, fixtures: Path, *, stream: bool, roots: str) -> dict[str, Any]:
    """Run one reduction of a generated NodeSet and report measured timings.

    ``roots`` is ``"namespace"`` (a ``namespaceUri`` selector, the worst case: every node
    is a root) or ``"subtree"`` (a single ``browseName`` root, the shape a wizard uses).
    """
    source = fixtures / f"bench-{size}.xml"
    nodesets = [source.as_posix(), (REPOSITORY_ROOT / "tests/data/ua_base.xml").as_posix()]
    config = LinkerConfig(
        nodesets=nodesets,
        mode="STRICT",
        roots=(
            [f"namespaceUri={NAMESPACE_URI}"]
            if roots == "namespace"
            else [f"browseName={ROOT_BROWSE_NAME}"]
        ),
        external=["http://opcfoundation.org/UA/"],
        validate_before_export=True,
    )
    tracemalloc.start()
    started = time.perf_counter()
    pipeline = LinkerPipeline(config, NodeSetSource(nodesets, "bench", stream=stream))
    model = pipeline.load()
    parse_ms = (time.perf_counter() - started) * 1000.0

    started = time.perf_counter()
    result = pipeline.run(export_output=False)
    analyze_ms = (time.perf_counter() - started) * 1000.0

    output = fixtures / f"bench-{size}-reduced.xml"
    started = time.perf_counter()
    exported = export(result.model, result.retained, output, external=result.external)
    export_ms = (time.perf_counter() - started) * 1000.0
    document = Path(exported).read_bytes()

    started = time.perf_counter()
    schema_error = None
    try:
        validate_nodeset_document(document)
    except Exception as exc:
        schema_error = f"{type(exc).__name__}: {str(exc)[:180]}"
    schema_ms = (time.perf_counter() - started) * 1000.0
    current, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()

    stats = result.statistics
    return {
        "size": size,
        "roots": roots,
        "parse_mode": "stream" if stream else "dom",
        "source_bytes": source.stat().st_size,
        "nodes": stats.original_nodes if stats else len(model.nodes),
        "retained": stats.retained_nodes if stats else 0,
        "removed": stats.removed_nodes if stats else 0,
        "external": stats.external_nodes if stats else 0,
        "validation_errors": len(result.validation.errors) if result.validation else 0,
        "parse_ms": round(parse_ms, 1),
        "analyze_ms": round(analyze_ms, 1),
        "export_ms": round(export_ms, 1),
        "schema_ms": round(schema_ms, 1),
        "output_bytes": len(document),
        "schema_check": schema_error or "ok",
        "python_heap_mb": round(current / 1048576, 1),
        "python_peak_mb": round(peak / 1048576, 1),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Benchmark the linker on synthetic NodeSets.")
    parser.add_argument("--sizes", default=",".join(str(size) for size in DEFAULT_SIZES))
    parser.add_argument("--out", default="scratch/bench")
    args = parser.parse_args()

    fixtures = Path(args.out)
    sizes = [int(text) for text in args.sizes.split(",")]
    for size in sizes:
        generate_nodeset(fixtures / f"bench-{size}.xml", size)
        generate_nodeset(fixtures / f"bench-{size}-v2.xml", size, variant=True)

    rows: list[dict[str, Any]] = []
    report = {"generated": "deterministic", "sizes": sizes, "rows": rows}

    def write_report() -> None:
        """Rewrite the report after every row so a killed run still leaves measured numbers."""
        (fixtures / "native.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")

    for stream, roots in ((False, "subtree"), (False, "namespace"), (True, "namespace")):
        for size in sizes:
            row = _benchmark(size, fixtures, stream=stream, roots=roots)
            rows.append(row)
            write_report()
            print(
                f"{row['size']:>7} {row['roots']:<9} {row['parse_mode']:<6} "
                f"nodes={row['nodes']:>7} "
                f"retained={row['retained']:>7} parse={row['parse_ms']:>9.1f}ms "
                f"analyze={row['analyze_ms']:>9.1f}ms export={row['export_ms']:>9.1f}ms "
                f"schema={row['schema_ms']:>8.1f}ms peak={row['python_peak_mb']:>6.1f}MB "
                f"check={row['schema_check']}"
            )
    fixtures.mkdir(parents=True, exist_ok=True)
    write_report()
    print(f"wrote {fixtures / 'native.json'}")


if __name__ == "__main__":
    main()
