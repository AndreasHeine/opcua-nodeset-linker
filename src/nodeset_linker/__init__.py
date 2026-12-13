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

import tomllib
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

from nodeset_linker.models.identifiers import ExpandedNodeId, NodeId
from nodeset_linker.models.node import UANode

__all__ = ["ExpandedNodeId", "NodeId", "UANode", "__version__"]


def _resolve_version() -> str:
    """The installed distribution's version, or `pyproject.toml` when nothing is installed.

    `pyproject.toml` is the primary source of the version, so a release bump cannot leave a second
    stale claim behind.  A source checkout with no installed distribution has no metadata, so the
    same file is read directly; that is also what the test suite sees.
    """
    try:
        return version("opcua-nodeset-linker")
    except PackageNotFoundError:
        # src/nodeset_linker/__init__.py -> repository root two levels up.
        pyproject = Path(__file__).resolve().parents[2] / "pyproject.toml"
        if not pyproject.exists():  # installed without metadata and no checkout to read
            raise RuntimeError(
                "cannot determine the nodeset-linker version: no installed distribution metadata "
                "and no pyproject.toml next to the source tree"
            ) from None
        return str(tomllib.loads(pyproject.read_text(encoding="utf-8"))["project"]["version"])


__version__ = _resolve_version()
