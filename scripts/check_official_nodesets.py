"""Check the linker against the official OPC UA NodeSet files.

Downloads the standard nodesets into ``scratch/nodesets`` (if they are not there), or uses a
local UA-Nodeset checkout with ``--submodule``. Runs them through the linker and validates the
sources and produced file against the repository's ``UANodeSet.xsd``. The files are several
megabytes, so the real-file check runs separately from the ordinary unit tests.

    python scripts/check_official_nodesets.py
    python scripts/check_official_nodesets.py --root browseName=IMachineryEquipmentType
    python scripts/check_official_nodesets.py --ref 1.05.05   # pin the nodeset source
    python scripts/check_official_nodesets.py --submodule UA-Nodeset  # use local files

The exit status is 0 only when *everything* passed: every source against the XSD and
semantically, the reduction, and the written file against both as well.  A source that does
not validate is a failed run, not a footnote.  Which sources were used is printed, because
``latest`` moves.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from pathlib import Path
from urllib.request import urlopen

from lxml.etree import XMLSchema

from nodeset_linker.config.schema import LinkerConfig
from nodeset_linker.pipeline import LinkerPipeline
from nodeset_linker.repository.model import load_nodesets
from nodeset_linker.utils.errors import ParseError
from nodeset_linker.utils.xml import MAX_XML_BYTES, parse_xml
from nodeset_linker.validator.semantic import SemanticValidator

BASE_URL = "https://raw.githubusercontent.com/OPCFoundation/UA-Nodeset/{ref}/"
OFFICIAL_FILES = [
    "Schema/Opc.Ua.NodeSet2.xml",
    "DI/Opc.Ua.Di.NodeSet2.xml",
    "Machinery/Opc.Ua.Machinery.NodeSet2.xml",
    "IA/Opc.Ua.IA.NodeSet2.xml",
]
SCHEMA = Path("tests/data/schema/UANodeSet.xsd")

#: A ref is interpolated into the URL, so only tag/branch/commit-shaped spellings pass:
#: no path separators, no scheme, no query characters that could redirect the request.
REF_PATTERN = re.compile(r"^[A-Za-z0-9._-]+$")

#: Seconds a single download may take before it is abandoned.
DOWNLOAD_TIMEOUT = 30

#: Bytes read per chunk while streaming a download into the cache.
DOWNLOAD_CHUNK_BYTES = 64 * 1024


def fetch(directory: Path, ref: str) -> list[Path]:
    """Fetch/cache official files in a directory unique to the requested ref."""
    cache_key = hashlib.sha256(ref.encode("utf-8")).hexdigest()
    cache_directory = directory / cache_key
    cache_directory.mkdir(parents=True, exist_ok=True)
    base = BASE_URL.format(ref=ref)
    paths: list[Path] = []
    for remote in OFFICIAL_FILES:
        path = cache_directory / Path(remote).name
        if not path.exists():
            # A partial download must never become a cache entry: write beside the
            # target and move it into place only after the stream is complete.
            staging = path.with_name(f"{path.name}.part")
            try:
                # The body is read in chunks and capped: the parse-time limit in
                # utils/xml.py only fires after the whole body is already in memory, so
                # an oversized or hostile response would be a memory blow-up first.
                with urlopen(base + remote, timeout=DOWNLOAD_TIMEOUT) as response:
                    remaining = MAX_XML_BYTES
                    with staging.open("wb") as handle:
                        while True:
                            chunk = response.read(DOWNLOAD_CHUNK_BYTES)
                            if not chunk:
                                break
                            remaining -= len(chunk)
                            if remaining < 0:
                                raise OSError(
                                    f"{remote} exceeds the {MAX_XML_BYTES} byte limit "
                                    "for XML documents"
                                )
                            handle.write(chunk)
                os.replace(staging, path)
            except OSError as exc:
                staging.unlink(missing_ok=True)
                raise OSError(f"download of {remote} failed: {exc}") from exc
            print(f"downloaded {remote} ({path.stat().st_size} bytes)")
        paths.append(path)
    return paths


def local_sources(directory: Path) -> list[Path]:
    """Use the same official files from a checked-out UA-Nodeset repository."""
    paths = [directory / name for name in OFFICIAL_FILES]
    missing = [str(path) for path in paths if not path.is_file()]
    if missing:
        raise OSError(
            f"missing local NodeSets: {', '.join(missing)}; "
            "initialize the submodule with git submodule update --init"
        )
    return paths


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()[:16]


def model_versions(path: Path) -> str:
    """The ``Model`` entries a file declares: what version of the model it is."""
    root = parse_xml(path).getroot()
    entries = [
        f"{child.get('ModelUri')}"
        f" v{child.get('Version') or '?'} ({child.get('PublicationDate') or '?'})"
        for child in root.iter()
        if child.tag.rpartition("}")[2] == "Model"
    ]
    return "; ".join(entries) or "no Model declaration"


def schema_version(xsd_path: Path) -> str:
    """The version of the schema itself, from its own annotation."""
    root = parse_xml(xsd_path).getroot()
    for child in root.iter():
        if child.tag.rpartition("}")[2] == "Model":
            version = child.get("Version")
            date = child.get("PublicationDate")
            return f"{child.get('ModelUri')} v{version} ({date})"
    return "unknown schema version"


def xsd_ok(path: Path, xsd: XMLSchema) -> bool:
    try:
        document = parse_xml(path)
    except ParseError as exc:  # an unreadable document is a failure, not a crash
        print(f"  {path.name}: cannot parse: {exc}")
        return False
    ok = xsd.validate(document)
    if not ok:
        print(f"  {path.name}: {str(xsd.error_log)[:500]}")
    return ok


def schema_failures(paths: list[Path], xsd: XMLSchema) -> int:
    """How many of ``paths`` the schema rejects — counted, so a failure cannot pass."""
    return sum(0 if xsd_ok(path, xsd) else 1 for path in paths)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--dir", default="scratch/nodesets", help="download cache and reduced output directory"
    )
    source = parser.add_mutually_exclusive_group()
    source.add_argument(
        "--ref",
        help="UA-Nodeset branch, tag or commit to download from (default: latest, which moves)",
    )
    source.add_argument(
        "--submodule", type=Path, help="use local UA-Nodeset files instead of downloading"
    )
    parser.add_argument(
        "--root",
        action="append",
        default=["browseName=IMachineryEquipmentType"],
        help="root selector for the reduction (repeatable)",
    )
    options = parser.parse_args()

    ref = options.ref if options.ref is not None else "latest"
    if not REF_PATTERN.fullmatch(ref):
        print(f"invalid ref: {ref!r} (expected a branch, tag or commit name)")
        return 1
    if not SCHEMA.exists():
        print(f"missing schema: {SCHEMA}")
        return 1
    try:
        xsd = XMLSchema(parse_xml(SCHEMA))
    except ParseError as exc:
        print(f"cannot parse schema: {exc}")
        return 1
    print(f"schema: {SCHEMA} - {schema_version(SCHEMA)}")
    try:
        if options.submodule is not None:
            print(f"source: local UA-Nodeset at {options.submodule}")
            sources = local_sources(options.submodule)
        else:
            print(f"source: OPCFoundation/UA-Nodeset ref={ref}")
            sources = fetch(Path(options.dir), ref)
    except OSError as exc:
        print(f"cannot load official nodesets: {exc}")
        return 1
    Path(options.dir).mkdir(parents=True, exist_ok=True)
    failures = schema_failures(sources, xsd)
    for source in sources:
        print(
            f"{source.name}: sha256 {sha256(source)}, {model_versions(source)},"
            f" schema valid = {xsd_ok(source, xsd)}"
        )
    model = load_nodesets([str(source) for source in sources])
    print(f"merged model: {model.node_count()} nodes, {len(model.namespaces)} namespaces")
    source_report = SemanticValidator(model).validate()
    failures += len(source_report.errors)
    print(f"source semantics: {source_report.summary()}")

    config = LinkerConfig(
        nodesets=[str(source) for source in sources],
        roots=options.root,
        output=str(Path(options.dir) / "reduced.xml"),
    )
    result = LinkerPipeline(config).run()
    output = Path(config.output)
    output_failures = schema_failures([output], xsd)
    failures += output_failures
    print(
        f"reduction: kept {len(result.retained)} of {result.model.node_count()},"
        f" schema valid = {output_failures == 0}"
    )
    print("statistics:", json.loads(result.statistics.as_json()))
    namespaces = json.loads(result.namespace_report.as_json())
    print("namespace subsets:", namespaces["namespace_subsets"])
    print("subset markers written:", namespaces["subset_markers_written"])

    reloaded = load_nodesets([str(output)])
    print(f"the written file reloads on its own: {reloaded.node_count()} nodes")
    written_report = SemanticValidator(reloaded).validate()
    failures += len(written_report.errors)
    print(f"written-file semantics: {written_report.summary()}")
    print("PASS" if failures == 0 else f"FAIL: {failures} failure(s)")
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
