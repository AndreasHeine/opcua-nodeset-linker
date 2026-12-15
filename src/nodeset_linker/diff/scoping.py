"""Scoping a diff to the namespaces and node classes a reviewer asked to see.

The CLI options ``--namespace``, ``--exclude-namespace`` and ``--node-class`` are the same
operation a library caller needs, so the logic lives here rather than in the CLI: both layers
filter *both* models, and a namespace left out loses its release metadata too (§11.1) so a
scoped report cannot state a version of a namespace it does not show.

A filter addresses a namespace by its URI or by the name the report shows (the declared
``Alias``, else the URI tail).  An include filter that matches nothing on either side is a hard
error: scoping both models to empty would report "No semantic differences found." and exit 0,
which reads as a clean release even under a breaking gate.
"""

from __future__ import annotations

from collections.abc import Sequence

from nodeset_linker.models.namespace import alias_from_uri
from nodeset_linker.models.node_class import NodeClass
from nodeset_linker.repository.model import SemanticModel
from nodeset_linker.utils.errors import ResolutionError
from nodeset_linker.utils.logging import LOGGER


def scope_model(
    model: SemanticModel,
    *,
    include_namespaces: Sequence[str] = (),
    exclude_namespaces: Sequence[str] = (),
    node_classes: Sequence[str] = (),
) -> SemanticModel:
    """A copy of the model limited to what the reviewer asked to see.

    Filters that address nothing are rejected by :func:`validate_namespace_filters` before this
    runs, so a scoped model is never empty because of a typo.
    """
    wanted = {spelling(name) for name in include_namespaces}
    unwanted = {spelling(name) for name in exclude_namespaces}
    classes = node_class_filter(node_classes)
    kept: set[str] = set()
    for uri in namespace_uris(model):
        spellings = namespace_spellings(model, uri)
        if wanted and not spellings & wanted:
            continue
        if spellings & unwanted:
            continue
        kept.add(uri)
    nodes = {
        node_id: node
        for node_id, node in model.nodes.items()
        if node_id.namespace in kept and (classes is None or node.node_class in classes)
    }
    LOGGER.debug(
        "scoped model to %d namespaces / %d nodes (include=%s exclude=%s classes=%s)",
        len(kept),
        len(nodes),
        sorted(wanted),
        sorted(unwanted),
        sorted(class_.value for class_ in classes) if classes else "all",
    )
    return SemanticModel(
        nodes=nodes,
        namespaces={uri: info for uri, info in model.namespaces.items() if uri in kept},
        documents=list(model.documents),
        models={uri: info for uri, info in model.models.items() if uri in kept},
        sources={node_id: source for node_id, source in model.sources.items() if node_id in nodes},
        declarations={
            node_id: declared
            for node_id, declared in model.declarations.items()
            if node_id in nodes
        },
        conflicts=[conflict for conflict in model.conflicts if conflict.node_id in nodes],
    )


def namespace_uris(model: SemanticModel) -> set[str]:
    """The namespaces a filter can address: the declared ones plus those nodes live in."""
    return {*model.namespaces, *(node.node_id.namespace for node in model.iter_nodes())}


def namespace_spellings(model: SemanticModel, uri: str) -> set[str]:
    """Every name a namespace filter matches for this URI."""
    spellings = {spelling(uri), spelling(alias_from_uri(uri) or "")}
    declared = model.namespaces.get(uri)
    if declared is not None and declared.alias:
        spellings.add(spelling(declared.alias))
    return spellings


def validate_namespace_filters(
    models: Sequence[SemanticModel],
    *,
    include_namespaces: Sequence[str] = (),
    exclude_namespaces: Sequence[str] = (),
) -> list[str]:
    """Reject an include filter that addresses nothing; report a stray exclude filter.

    Returns the ``--exclude-namespace`` names that matched nothing (a notice, not an error: an
    exclude filter that matches nothing simply drops nothing).  Raises
    :class:`~nodeset_linker.utils.errors.ResolutionError` for an unmatched include filter.
    """
    if not include_namespaces and not exclude_namespaces:
        return []
    names = {
        spelling
        for model in models
        for uri in namespace_uris(model)
        for spelling in namespace_spellings(model, uri)
    }
    unmatched = [name for name in include_namespaces if spelling(name) not in names]
    if unmatched:
        raise ResolutionError(
            f"--namespace matches no namespace in either side: {', '.join(unmatched)}; "
            "a filter that matches nothing would report nothing"
        )
    return sorted({name for name in exclude_namespaces if spelling(name) not in names})


def spelling(name: str) -> str:
    """A namespace or node-class name as a filter compares it: case-insensitive, trimmed."""
    return name.strip().casefold()


def node_class_filter(names: Sequence[str]) -> frozenset[NodeClass] | None:
    """The node classes a filter keeps, or ``None`` when no filter was given."""
    if not names:
        return None
    valid = {member.value.lower(): member for member in NodeClass}
    classes: set[NodeClass] = set()
    for name in names:
        member = valid.get(spelling(name))
        if member is None:
            raise ResolutionError(
                f"unknown node class {name!r}; known classes: {', '.join(sorted(valid))}"
            )
        classes.add(member)
    return frozenset(classes)
