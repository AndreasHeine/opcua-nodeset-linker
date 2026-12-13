"""Stable semantic identities for OPC UA nodes and references."""

from __future__ import annotations

from nodeset_linker.models.identifiers import ExpandedNodeId, NodeId
from nodeset_linker.models.node import Reference

Identity = tuple[str, NodeId, str | None]

#: A control separator cannot occur in well-formed XML attributes, unlike ``|`` which is legal
#: inside string NodeIds. This encoding is internal only; reports use ``ExpandedNodeId.as_xml()``.
_IDENTITY_SEPARATOR = "\x1f"


def identity(node_id: ExpandedNodeId) -> Identity:
    """The OPC UA identity tuple: namespace URI, local identifier and server URI."""
    return (node_id.namespace, node_id.identifier, node_id.server_uri)


def _reference_name(ref: Reference) -> str:
    """The name of a reference's type, as the document spelled it."""
    return ref.type_name or (str(ref.reference_type) if ref.reference_type is not None else "")


def _identity_text(node_id: ExpandedNodeId) -> str:
    """Internal text key for an ExpandedNodeId; never use this in user-facing output."""
    return _IDENTITY_SEPARATOR.join(
        (node_id.namespace, node_id.identifier.as_xml(), node_id.server_uri or "")
    )


def _identity_parts(identity_text: str) -> tuple[str, str, str | None]:
    """The namespace, identifier and server an identity text encodes."""
    namespace, local, server = identity_text.split(_IDENTITY_SEPARATOR)
    return namespace, local, server or None


def _identity_node(identity_text: str) -> ExpandedNodeId:
    """The identifier an identity text describes."""
    namespace, local, server = _identity_parts(identity_text)
    return ExpandedNodeId(
        identifier=NodeId.parse(local), namespace_uri=namespace, server_uri=server
    )
