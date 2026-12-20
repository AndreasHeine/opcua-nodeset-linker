"""Shared identity, label and lookup primitives used by every change module.

Part of the semantic diff engine; see :mod:`nodeset_linker.diff.engine` for the dispatcher.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from nodeset_linker.diff.identity import (
    Identity,
    identity_node,
    identity_text,
)
from nodeset_linker.diff.index import ModelIndex
from nodeset_linker.diff.model import (
    NodeEntry,
    NodeModification,
    RenumberedNode,
)
from nodeset_linker.diff.rules import RuleVerdict
from nodeset_linker.models.dependency import MandatoryLevel
from nodeset_linker.models.identifiers import UA_NAMESPACE_URI, ExpandedNodeId, QualifiedName
from nodeset_linker.models.node import (
    EnumValue,
    OptionSetValue,
    StructureField,
    UANode,
    UnionAlternative,
    mandatory_level_of,
)
from nodeset_linker.models.node_class import ModellingRule, NodeClass

#: Removing one of these references breaks a contract instead of only navigation.
HARD_REFERENCES = frozenset(
    {"HasSubtype", "HasTypeDefinition", "HasInterface", "HasEncoding", "GeneratesEvent"}
)
#: Removing one of these is navigation-only and therefore never breaking.
SOFT_REFERENCES = frozenset({"Organizes", "HasDescription"})
#: Where a node sits in its hierarchy is judged as a hierarchy change (§3.2.9, §3.2.10,
#: §3.2.13, §3.2.15), not as a reference change, so it is reported once.
HIERARCHY_REFERENCES = frozenset({"HasSubtype", "HasTypeDefinition", "HasInterface"})
#: The deprecation marker of the paper (§14.2): adding it informs consumers, removing it
#: leaves them reading a node that was announced as deprecated.
DEPRECATION_REFERENCES = frozenset({"IsDeprecated"})
# Description references on method arguments (§5): they carry documentation, not a contract.
ARGUMENT_DESCRIPTION_REFERENCES = frozenset(
    {"HasArgumentDescription", "HasOptionalInputArgumentDescription"}
)
#: A deprecation object names the version that deprecated the node (§14.3.2), for example
#: ``<SpecName>Version1_02``; a replacement type names itself with a version suffix (§11.2.6).
DEPRECATION_OBJECT_NAME = re.compile(r"Version\d+(?:_\d+)?$")
VERSION_SUFFIX = re.compile(r"\d+$")
#: ConformanceUnits and Profiles of a companion namespace (§12.1, §12.2).  Found by BrowseName,
#: never by identifier, so the engine works without the OPC UA base nodeset loaded.
CONFORMANCE_UNIT_NAME = "ConformanceUnit"
PROFILE_NAME = "Profile"
#: The two OPC UA types that decide whether a hierarchy change sits inside a filtering
#: hierarchy (§3.2.9, §3.2.15).  Both are found by BrowseName, never by identifier, so the
#: engine works without the OPC UA base nodeset loaded.
UA_EVENT_BASE_NAME = "BaseEventType"
UA_HIERARCHICAL_REFERENCE_NAME = "HierarchicalReference"

#: Default for comparison helpers that run without a paired-move map.
_NO_MOVES: Mapping[str, str] = {}

#: Namespace metadata attribute → the rule that judges a change of it (§11.1, §11.2, §11.3).
_METADATA_RULES: Mapping[str, str] = {
    "alias": "namespace_alias_changed",
    "version": "namespace_version_changed",
    "publication_date": "namespace_publication_date_changed",
    "xml_schema_uri": "namespace_xml_schema_uri_changed",
    "model_version": "namespace_model_version_changed",
}

#: Namespace metadata whose *spelling* may differ while the claim is the same: a display
#: ``Version`` pads its segments (``1.05.03``), a ``ModelVersion`` is SemVer (``1.5.3``).  Both
#: are judged on the numeric core, so a re-spelled release is not a release move (§11.1, F.2).
_VERSION_ATTRIBUTES = frozenset({"version", "model_version"})

#: Namespace metadata that two source documents must not declare differently (§11.2); the
#: merge keeps one spelling, so a published file can carry metadata no document claimed.
_CONFLICT_ATTRIBUTES: Mapping[str, str] = {
    "version": "Version",
    "publication_date": "PublicationDate",
    "xml_schema_uri": "XmlSchemaUri",
    "model_version": "ModelVersion",
}

#: Definition members whose optional attributes still carry semantic meaning.
FIELD_METADATA_LABELS: tuple[tuple[str, str], ...] = (
    ("symbolic_name", "SymbolicName"),
    ("value_rank", "ValueRank"),
    ("array_dimensions", "ArrayDimensions"),
    ("max_string_length", "MaxStringLength"),
    ("allow_sub_types", "AllowSubTypes"),
)

MEMBER_LABELS = {"display_name": "DisplayName", "description": "Description"}

#: Attributes that spell out identity in document-local form.  Their ``NamespaceIndex``
#: changes when a nodeset is merged or re-exported, so they are compared as model fields
#: (BrowseName, SymbolicName, references) instead of as raw XML text.
DOCUMENT_LOCAL_ATTRIBUTES = frozenset(
    {
        "NodeId",
        "BrowseName",
        "DataType",
        "SymbolicName",
        "ParentNodeId",
        "MethodDeclarationId",
        "Handle",
        "TypeId",
        "TargetId",
        "DefinitionType",
    }
)

@dataclass(frozen=True, slots=True)
class NamespaceTotals:
    """How much one namespace contributed: nodes, references, data types."""

    nodes: int = 0
    references: int = 0
    datatypes: int = 0


#: One member of a definition, whatever kind of definition carries it.
DefinitionMember = StructureField | EnumValue | OptionSetValue | UnionAlternative

#: How a member of each definition kind is named in a report (§3.2.4, §3.2.5, §3.2.6, §3.2.7).
_MEMBER_KIND_LABELS = {
    "Enum": "enumeration value",
    "OptionSet": "OptionSet bit",
    "Union": "Union alternative",
    "Structure": "field",
}


def _is_deprecated(node: UANode) -> bool:
    """Whether a node carries an ``IsDeprecated`` reference (§14.2)."""
    return any(reference.type_name in DEPRECATION_REFERENCES for reference in node.references)

def _conformance_role(node: UANode) -> str | None:
    """Whether a node declares a ConformanceUnit or a Profile (§12.1, §12.2)."""
    if node.node_class is not NodeClass.OBJECT or node.node_id.namespace == UA_NAMESPACE_URI:
        return None
    if node.browse_name.name == CONFORMANCE_UNIT_NAME:
        return "cu"
    if node.browse_name.name == PROFILE_NAME:
        return "profile"
    return None

def _sort_key(node_identity: Identity) -> tuple[str, str, str, str]:
    namespace, identifier, server = node_identity
    return (namespace, server or "", identifier.kind.value, identifier.value)

def _entry(
    node: UANode, index: ModelIndex, *, verdicts: tuple[RuleVerdict, ...] = ()
) -> NodeEntry:
    return NodeEntry(
        label=_label(node),
        node_id=node.node_id,
        node_class=node.node_class.value,
        namespace=index.alias(node.node_id.namespace),
        namespace_uri=node.node_id.namespace,
        verdicts=verdicts,
    )

def _is_explicitly_mandatory(node: UANode) -> bool:
    """Only an explicit ``Mandatory``/``MandatoryPlaceholder`` declaration tightens a contract.

    The OPC UA namespace declares no rules at all, so its nodes must not be read as
    mandatory here — removing a standard folder node is not a modelling decision of the model.
    """
    if node.node_id.namespace == UA_NAMESPACE_URI:
        return False
    return (
        node.modelling_rule in {ModellingRule.MANDATORY, ModellingRule.MANDATORY_PLACEHOLDER}
        and mandatory_level_of(node) is MandatoryLevel.MANDATORY
    )

def _reference_label(index: ModelIndex, node_id: ExpandedNodeId | None) -> str | None:
    """The target of a hierarchy attribute, named the way the report names other targets."""
    if node_id is None:
        return None
    return index.label(node_id)

def _resolve(identity_text: str, moved: Mapping[str, str]) -> str:
    """The identifier a paired move carries now.

    A renumbered node is the same node (§3.2.17), so anything pointing at it — a reference, a
    base type, a type definition, a datatype — describes the same contract and is not a second
    change; the move is reported once, on the node.
    """
    return moved.get(identity_text, identity_text)

def _same_target(
    old_value: ExpandedNodeId | None, new_value: ExpandedNodeId | None, moved: Mapping[str, str]
) -> bool:
    """Whether two spelled identifiers name the same node once paired moves are resolved."""
    if old_value == new_value:
        return True
    if old_value is None or new_value is None:
        return False
    return _resolve(identity_text(old_value), moved) == _resolve(identity_text(new_value), moved)

def _lookup(index: ModelIndex, identity_text: str) -> UANode | None:
    return index.node(identity_node(identity_text))

def _target_label(index: ModelIndex, identity_text: str, is_forward: bool) -> str:
    label = index.label(identity_node(identity_text))
    return label if is_forward else f"{label} (inverse)"

def _move_reason(modification: NodeModification | RenumberedNode) -> str:
    """How an entry-level verdict reads: a renumbering shows the identifier it moved."""
    if isinstance(modification, RenumberedNode):
        old = modification.old_node_id.identifier.as_xml()
        new = modification.new_node_id.identifier.as_xml()
        return f"identifier moved: {old} → {new}"
    return "hierarchy changed"

def node_label(node: UANode) -> str:
    """Browse name, falling back to DisplayName and finally the identifier."""
    return node.browse_name.name or node.display_name or node.node_id.identifier.as_xml()


#: Internal alias used by the change modules; the public name is ``node_label``.
_label = node_label

def _qualified_name(name: QualifiedName, index: ModelIndex) -> str:
    """Browse name qualified by its namespace alias; the OPC UA namespace stays bare."""
    if name.namespace_uri and name.namespace_uri != UA_NAMESPACE_URI:
        return f"{index.alias(name.namespace_uri)}:{name.name}"
    return name.name

def _semantic_attributes(node: UANode) -> Mapping[str, str]:
    """The leftover XML attributes that are not identity spellings.

    Symmetric is judged on its own (§3.2.14), so it never rides along with an attribute edit
    that is only informational.
    """
    return {
        key: value
        for key, value in node.attributes.items()
        if key not in DOCUMENT_LOCAL_ATTRIBUTES and key != "Symmetric"
    }

def _spell_value(value: object) -> str | None:
    if isinstance(value, tuple):
        return _joined([str(item) for item in value])
    return _text(value)

def _joined(values: Sequence[str]) -> str | None:
    return ", ".join(values) if values else None

def _normalized(value: str | None) -> str:
    """Whitespace-insensitive value text — XML formatting is not a semantic change."""
    return " ".join(value.split()) if value else ""

def _text(value: object) -> str | None:
    return str(value) if value is not None else None

