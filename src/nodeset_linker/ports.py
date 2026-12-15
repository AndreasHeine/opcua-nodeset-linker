"""Library seams: how a semantic model is obtained, without touching files or Click.

The pipeline and the diff API are given a :class:`ModelSource` instead of reading paths
themselves, so an embedder that already holds documents in memory (a service, a test, a
generator) supplies them directly.  Three implementations cover the ordinary cases:

``NodeSetSource``
    One or more NodeSet files, merged into one model.
``BundleSource``
    A split-export bundle: a directory with ``manifest.json`` (or that manifest itself).
``InMemorySource``
    A model that is already built — from :func:`~nodeset_linker.repository.model.build_model`
    or from another layer.

Loading is deliberately tolerant of an inconsistent re-declaration (``tolerate_duplicates``)
for review paths: the merge keeps the first declaration and records a
:class:`~nodeset_linker.repository.model.MergeConflict`, which the diff reports as an advisory
finding instead of aborting the comparison.
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Protocol, runtime_checkable

from nodeset_linker.repository.bundle import bundle_files
from nodeset_linker.repository.model import SemanticModel, load_nodesets


@runtime_checkable
class ModelSource(Protocol):
    """Something that yields one semantic model."""

    #: Where the model came from, for the report header.
    label: str

    def load(self, *, tolerate_duplicates: bool = False) -> SemanticModel:
        """Return the model this source describes."""
        ...


class NodeSetSource:
    """NodeSet files merged into one model."""

    def __init__(
        self,
        paths: Sequence[Path | str],
        label: str = "nodesets",
        *,
        stream: bool = False,
        cap: int | None = None,
    ) -> None:
        self.paths = [Path(path) for path in paths]
        self.label = label
        self.stream = stream
        self.cap = cap

    def load(self, *, tolerate_duplicates: bool = False) -> SemanticModel:
        return load_nodesets(
            self.paths, tolerate_duplicates=tolerate_duplicates, stream=self.stream, cap=self.cap
        )


class BundleSource:
    """A split-export bundle, whose namespace files merge into one model."""

    def __init__(
        self,
        path: Path | str,
        label: str = "bundle",
        *,
        stream: bool = False,
        cap: int | None = None,
    ) -> None:
        self.path = Path(path)
        self.label = label
        self.stream = stream
        self.cap = cap

    def files(self) -> list[Path]:
        """The documents the bundle represents, resolved and checked to stay inside it."""
        return bundle_files(self.path, self.label)

    def load(self, *, tolerate_duplicates: bool = False) -> SemanticModel:
        return load_nodesets(
            self.files(), tolerate_duplicates=tolerate_duplicates, stream=self.stream, cap=self.cap
        )


class InMemorySource:
    """A model that is already in memory; nothing is read."""

    def __init__(self, model: SemanticModel, label: str = "memory") -> None:
        self.model = model
        self.label = label

    def load(self, *, tolerate_duplicates: bool = False) -> SemanticModel:
        # Nothing to merge, so a duplicate tolerance request has nothing to act on.
        return self.model


def model_source(
    path: Path | str, label: str = "input", *, stream: bool = False
) -> ModelSource:
    """The source a path describes: a bundle if it has a manifest, otherwise files.

    One entry point for both input shapes, which is what the CLI and library callers need:
    a diff side may be a single NodeSet or a namespace-split export.  ``stream=True`` reads the
    documents incrementally, so a large input costs its nodes rather than a DOM tree.
    """
    source = Path(path)
    if source.is_dir() or source.name == "manifest.json":
        return BundleSource(source, label, stream=stream)
    return NodeSetSource([source], label, stream=stream)
