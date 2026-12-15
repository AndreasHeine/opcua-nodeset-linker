"""OPC UA NodeSet Linker — semantic dependency linker and tree shaker.

The package is organised as a clean-architecture stack:

* ``parser`` / ``repository``  — XML is only a serialization format; they turn it
  into the semantic domain model.
* ``graph``                    — semantic graph engine, independent of XML.
* ``resolver``                 — dependency closure over the semantic graph.
* ``retention`` / ``policies`` — decisions about which nodes survive.
* ``validator``                — semantic correctness gate before export.
* ``exporter``                 — writes merged or namespace-split NodeSets and assigns
  NamespaceIndexes (the only place indexes exist).
* ``reports`` / ``explain``    — traceability of *why* every node is retained.
* ``cli`` / ``config``         — human-facing entry points.

Dependencies flow inward only: outer layers may import inner layers, never the
reverse.  ``models`` and ``utils`` depend on nothing inside the package.
"""

from __future__ import annotations

import re
import tomllib
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

from nodeset_linker.models.identifiers import ExpandedNodeId, NodeId
from nodeset_linker.models.node import UANode

__all__ = ["ExpandedNodeId", "NodeId", "UANode", "__version__"]

# PEP 440 normalizes a pre-release to a compact core (`1.0.0b0`), which is what distribution
# metadata carries.  A release is announced in words (`1.0.0-beta`, tag `v1.0.0-beta`), so the
# version a consumer reads is re-spelled from the canonical form instead of printing the core.
_CANONICAL_VERSION = re.compile(
    r"^(\d+(?:\.\d+)*)(?:[-_.]?(alpha|beta|rc|a|b|c|r|dev|post)(?:[-_.]?(\d+))?)?$"
)
_PRE_RELEASE_WORDS = {
    "alpha": "alpha",
    "a": "alpha",
    "beta": "beta",
    "b": "beta",
    "rc": "rc",
    "c": "rc",
    "r": "rc",
}


def _display_version(raw: str) -> str:
    """The words a release is announced in, from whatever canonical spelling metadata carries.

    `1.0.0b0` becomes `1.0.0-beta`, `1.4.0a1` becomes `1.4.0-alpha.1`; a plain release and a value
    that is not a version at all are returned as written, so a broken claim is never repaired into
    something that looks valid.
    """
    match = _CANONICAL_VERSION.match(raw.strip())
    if match is None or match.group(2) in {"dev", "post"}:
        return raw
    base, word, number = match.group(1), match.group(2), match.group(3)
    if word is None:
        return base
    # A canonical short form always carries its number (`1.4.0a1`); a bare `1.4.0a` is not a
    # version, so it is left as written rather than repaired into a plausible pre-release.
    if word in {"a", "b", "c", "r", "rc"} and not number:
        return raw
    spelled = _PRE_RELEASE_WORDS[word]
    suffix = f".{number.lstrip('0')}" if number and number.lstrip("0") else ""
    return f"{base}-{spelled}{suffix}"


def _resolve_version() -> str:
    """The installed distribution's version, or `pyproject.toml` when nothing is installed.

    `pyproject.toml` is the primary source of the version, so a release bump cannot leave a second
    stale claim behind.  A source checkout with no installed distribution has no metadata, so the
    same file is read directly; that is also what the test suite sees.
    """
    try:
        return _display_version(version("opcua-nodeset-linker"))
    except PackageNotFoundError:
        # src/nodeset_linker/__init__.py -> repository root two levels up.
        pyproject = Path(__file__).resolve().parents[2] / "pyproject.toml"
        declared = tomllib.loads(pyproject.read_text(encoding="utf-8"))["project"]["version"]
        return _display_version(str(declared))


__version__ = _resolve_version()
