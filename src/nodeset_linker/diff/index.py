"""Identity-keyed indexes derived from semantic models for diff operations."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Self

from nodeset_linker.diff.identity import Identity, identity, identity_text, reference_name
from nodeset_linker.models.identifiers import UA_NAMESPACE_URI, ExpandedNodeId
from nodeset_linker.models.namespace import alias_from_uri
from nodeset_linker.models.node import UANode, UAVariable
from nodeset_linker.models.standard import STANDARD_DATA_TYPE_NAMES
from nodeset_linker.repository.model import SemanticModel


@dataclass(frozen=True, slots=True)
class ModelIndex:
    """A model plus identity-keyed nodes and derived lookup tables.

    Identity is ``(namespaceUri, identifier, serverUri)`` — the same triple an
    ``ExpandedNodeId`` compares on. ``ServerUri`` is part of it on purpose: an identifier
    qualified against another server names a different node than the same identifier in this
    server's own address space, and leaving it out would make re-qualification invisible and
    let server-qualified twins overwrite each other in the index.
    """

    model: SemanticModel
    nodes: dict[Identity, UANode]
    #: Supertypes per node and subtype children per type, read from the HasSubtype edges.
    supertypes: dict[str, tuple[str, ...]] = field(default_factory=dict)
    subtypes: dict[str, tuple[str, ...]] = field(default_factory=dict)
    #: Interface targets per implementing node, from either reference direction.
    interfaces: dict[str, frozenset[str]] = field(default_factory=dict)
    #: Argument variables per method, keyed by the method's identity text.
    arguments: dict[str, list[ExpandedNodeId]] = field(default_factory=dict)

    @classmethod
    def of(cls, model: SemanticModel) -> Self:
        nodes = {identity(node.node_id): node for node in model.iter_nodes()}
        parents: dict[str, tuple[str, ...]] = {}
        children: dict[str, list[str]] = {}
        interfaces: dict[str, set[str]] = {}
        arguments: dict[str, list[ExpandedNodeId]] = {}
        for node in nodes.values():
            own = identity_text(node.node_id)
            for reference in node.references:
                name = reference_name(reference)
                target = identity_text(reference.target)
                if name == "HasInterface":
                    implementer, interface = (
                        (own, target) if reference.is_forward else (target, own)
                    )
                    interfaces.setdefault(implementer, set()).add(interface)
                elif name == "HasSubtype":
                    parent, child = (own, target) if reference.is_forward else (target, own)
                    parents[child] = tuple(sorted({*parents.get(child, ()), parent}))
                    children.setdefault(parent, []).append(child)
            if isinstance(node, UAVariable):
                # An argument hangs on its method by ParentNodeId or an inverse HasProperty.
                method_ids: list[ExpandedNodeId] = [
                    *([node.parent_node_id] if node.parent_node_id is not None else []),
                    *(
                        ref.target
                        for ref in node.references
                        if reference_name(ref) == "HasProperty" and not ref.is_forward
                    ),
                ]
                for method_id in method_ids:
                    arguments.setdefault(identity_text(method_id), []).append(node.node_id)
        return cls(
            model=model,
            nodes=nodes,
            supertypes=parents,
            subtypes={key: tuple(sorted(values)) for key, values in children.items()},
            interfaces={key: frozenset(values) for key, values in interfaces.items()},
            arguments=arguments,
        )

    def node(self, node_id: ExpandedNodeId) -> UANode | None:
        return self.nodes.get(identity(node_id))

    def label(self, node_id: ExpandedNodeId) -> str:
        """Name plus stable identifier, with offline standard datatype fallbacks."""
        node = self.node(node_id)
        identifier = (
            node_id.identifier.as_xml()
            if node_id.namespace == UA_NAMESPACE_URI and node_id.server_uri is None
            else node_id.as_xml()
        )
        name: str | None = None
        if node is not None:
            name = node.browse_name.name or node.display_name
        if not name and node_id.namespace == UA_NAMESPACE_URI and node_id.server_uri is None:
            name = STANDARD_DATA_TYPE_NAMES.get(identifier)
        return f"{name} ({identifier})" if name and name != identifier else identifier

    def alias(self, uri: str) -> str:
        namespace = self.model.namespaces.get(uri)
        if namespace and namespace.alias:
            return namespace.alias
        return alias_from_uri(uri) or uri
