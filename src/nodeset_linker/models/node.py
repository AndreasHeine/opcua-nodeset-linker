"""Domain objects for OPC UA nodes — immutable, strongly typed.

The XML document is a serialization format, not modelling truth.  Everything the
system reasons about lives in these objects.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from types import MappingProxyType
from typing import Self

from nodeset_linker.models.dependency import MandatoryLevel
from nodeset_linker.models.identifiers import ExpandedNodeId, QualifiedName
from nodeset_linker.models.namespace import RolePermission
from nodeset_linker.models.node_class import ModellingRule, NodeClass, NodeRole

_EMPTY_ATTRIBUTES: Mapping[str, str] = MappingProxyType({})


@dataclass(frozen=True, slots=True)
class Reference:
    """A semantic reference between two nodes.

    ``is_forward`` describes the OPC UA direction as written in the source document;
    the resolver uses it to distinguish dependencies from inverse navigation.

    ``reference_type`` is the *identifier* of the reference type; ``type_name`` is its
    browse name (the alias used in XML).  Either side may be missing in a source
    document — an alias-less file gives only names, a numeric id gives only ids — and
    the repository fills the missing side once all documents are merged.
    """

    target: ExpandedNodeId
    reference_type: ExpandedNodeId | None = None
    type_name: str = ""
    is_forward: bool = True


@dataclass(frozen=True, slots=True)
class FieldMetadata:
    """The optional attributes a ``DataTypeField`` may carry (OPC 10000-6, *DataTypeField*).

    Optional XML attributes are retained on every DataTypeField shape, including union and
    enumeration entries. Omitted values normalize to their XSD defaults for comparisons:
    ``ValueRank`` -1, ``ArrayDimensions`` empty, ``MaxStringLength`` 0, ``Value`` -1,
    ``AllowSubTypes`` false and ``IsOptional`` false. The actual datatype belongs on
    ``StructureField`` or ``UnionAlternative`` and is not duplicated in this metadata object.
    """

    symbolic_name: str | None = None
    value_rank: int | None = None
    array_dimensions: tuple[str, ...] = ()
    max_string_length: int | None = None
    allow_sub_types: bool = False
    value: int | None = None
    is_optional: bool = False


@dataclass(frozen=True, slots=True)
class LocalizedText:
    """A NodeSet LocalizedText value, retaining its locale."""

    text: str
    locale: str | None = None


@dataclass(frozen=True, slots=True)
class StructureField:
    """One field of a ``StructureDefinition``."""

    name: str
    data_type: ExpandedNodeId
    description: str | None = None
    display_name: str | None = None
    is_optional: bool = False
    metadata: FieldMetadata = field(default_factory=FieldMetadata)
    display_names: tuple[LocalizedText, ...] = ()
    descriptions: tuple[LocalizedText, ...] = ()


@dataclass(frozen=True, slots=True)
class EnumValue:
    """One value of an ``EnumDefinition``."""

    name: str
    value: int
    description: str | None = None
    display_name: str | None = None
    metadata: FieldMetadata = field(default_factory=FieldMetadata)
    display_names: tuple[LocalizedText, ...] = ()
    descriptions: tuple[LocalizedText, ...] = ()


@dataclass(frozen=True, slots=True)
class UnionAlternative:
    """One alternative of a ``UnionDefinition``."""

    name: str
    data_type: ExpandedNodeId
    description: str | None = None
    display_name: str | None = None
    metadata: FieldMetadata = field(default_factory=FieldMetadata)
    is_optional: bool = False
    display_names: tuple[LocalizedText, ...] = ()
    descriptions: tuple[LocalizedText, ...] = ()


@dataclass(frozen=True, slots=True)
class OptionSetValue:
    """One bit value of an ``OptionSetDefinition``."""

    name: str
    value: int
    description: str | None = None
    display_name: str | None = None
    metadata: FieldMetadata = field(default_factory=FieldMetadata)
    display_names: tuple[LocalizedText, ...] = ()
    descriptions: tuple[LocalizedText, ...] = ()


@dataclass(frozen=True, slots=True)
class Definition:
    """The structured definition attached to a data type node."""

    kind: str
    fields: tuple[StructureField, ...] = ()
    enum_values: tuple[EnumValue, ...] = ()
    union_alternatives: tuple[UnionAlternative, ...] = ()
    option_set_values: tuple[OptionSetValue, ...] = ()
    name: str | None = None
    symbolic_name: str | None = None
    name_namespace_uri: str | None = None
    name_namespace_index: int | None = field(default=None, compare=False, repr=False)


@dataclass(frozen=True, slots=True)
class UANode:
    """Base representation of any OPC UA node."""

    node_id: ExpandedNodeId
    browse_name: QualifiedName
    node_class: NodeClass
    role: NodeRole
    display_name: str | None = None
    description: str | None = None
    references: tuple[Reference, ...] = ()
    modelling_rule: ModellingRule = ModellingRule.NO_RULE
    is_abstract: bool = False
    attributes: Mapping[str, str] = _EMPTY_ATTRIBUTES
    symbolic_name: str | None = None
    parent_node_id: ExpandedNodeId | None = None
    method_declaration_id: ExpandedNodeId | None = None
    categories: tuple[str, ...] = ()
    documentation: str | None = None
    value_xml: str | None = None
    """Serialised ``<Value>`` element; kept verbatim so values survive a reduction."""
    value_semantics_key: tuple[object, ...] | None = field(default=None, repr=False, compare=False)
    """Parsed value content with document-local NodeId/QualifiedName indexes normalized.

    This is derived parser state for semantic equality during repository merges. The original
    XML stays in ``value_xml`` for lossless export.
    """
    value_dependencies: tuple[tuple[str, ExpandedNodeId], ...] = ()
    """Source spellings and resolved IDs of encoding and argument datatypes in Value."""
    extensions_xml: tuple[str, ...] = ()
    role_permissions_xml: tuple[str, ...] = ()
    role_permissions: tuple[RolePermission, ...] = ()
    inverse_name: str | None = None
    display_names: tuple[LocalizedText, ...] = ()
    descriptions: tuple[LocalizedText, ...] = ()
    inverse_names: tuple[LocalizedText, ...] = ()
    translations_xml: tuple[str, ...] = ()
    argument_descriptions_xml: tuple[str, ...] = ()
    value_identifiers: tuple[tuple[str, ExpandedNodeId], ...] = ()
    value_qualified_names: tuple[tuple[str, str], ...] = ()

    def __post_init__(self) -> None:
        """Copy attribute input into a read-only mapping, including caller-owned dictionaries."""
        object.__setattr__(self, "attributes", MappingProxyType(dict(self.attributes)))

    @property
    def type_definition(self) -> ExpandedNodeId | None:
        for ref in self.references:
            if ref.type_name == "HasTypeDefinition":
                return ref.target
        return None

    def reference_of(self, type_name: str) -> tuple[ExpandedNodeId, ...]:
        return tuple(r.target for r in self.references if r.type_name == type_name)

    def with_references(self, references: tuple[Reference, ...]) -> Self:
        return replace(self, references=references)

    def with_value(self, value_xml: str | None) -> Self:
        """A copy carrying a different serialised ``<Value>`` element."""
        return replace(self, value_xml=value_xml)


@dataclass(frozen=True, slots=True)
class UAObject(UANode):
    """``UAObject`` instance."""

    # The class *is* the node class: redeclaring the fields with defaults keeps the
    # constructors typed.  A `**kwargs: object` __init__ made every field an `object` and
    # silenced mypy on each `super().__init__(**kwargs)` call.
    node_class: NodeClass = NodeClass.OBJECT
    role: NodeRole = NodeRole.INSTANCE


@dataclass(frozen=True, slots=True)
class UAVariable(UANode):
    """``UAVariable`` instance; carries its semantic datatype."""

    node_class: NodeClass = NodeClass.VARIABLE
    role: NodeRole = NodeRole.INSTANCE
    data_type: ExpandedNodeId | None = field(default=None, kw_only=True)
    value_rank: int | None = field(default=None, kw_only=True)
    array_dimensions: tuple[str, ...] = field(default=(), kw_only=True)

    @property
    def is_argument(self) -> bool:
        return self.role is NodeRole.ARGUMENT


@dataclass(frozen=True, slots=True)
class UAMethod(UANode):
    """``UAMethod`` instance."""

    node_class: NodeClass = NodeClass.METHOD
    role: NodeRole = NodeRole.METHOD


@dataclass(frozen=True, slots=True)
class UAObjectType(UANode):
    """``UAObjectType`` — a type definition of an object."""

    node_class: NodeClass = NodeClass.OBJECT_TYPE
    role: NodeRole = NodeRole.TYPE_DEFINITION


@dataclass(frozen=True, slots=True)
class UAVariableType(UANode):
    """``UAVariableType`` — a type definition of a variable."""

    node_class: NodeClass = NodeClass.VARIABLE_TYPE
    role: NodeRole = NodeRole.TYPE_DEFINITION
    data_type: ExpandedNodeId | None = field(default=None, kw_only=True)
    value_rank: int | None = field(default=None, kw_only=True)
    array_dimensions: tuple[str, ...] = field(default=(), kw_only=True)


@dataclass(frozen=True, slots=True)
class UADataType(UANode):
    """``UADataType`` — including abstract base types and structured types."""

    node_class: NodeClass = NodeClass.DATA_TYPE
    role: NodeRole = NodeRole.TYPE_DEFINITION
    definition: Definition | None = field(default=None, kw_only=True)
    is_encoding: bool = field(default=False, kw_only=True)


@dataclass(frozen=True, slots=True)
class UAReferenceType(UANode):
    """``UAReferenceType`` — standard or custom reference type."""

    node_class: NodeClass = NodeClass.REFERENCE_TYPE
    role: NodeRole = NodeRole.BASE_TYPE


@dataclass(frozen=True, slots=True)
class UAView(UANode):
    """``UAView`` — an organised subset of the address space."""

    node_class: NodeClass = NodeClass.VIEW
    role: NodeRole = NodeRole.VIEW


@dataclass(frozen=True, slots=True)
class UAInterface(UANode):
    """``UAInterface`` — an interface type (OPC UA Part 3 interfaces)."""

    node_class: NodeClass = NodeClass.INTERFACE
    role: NodeRole = NodeRole.INTERFACE


@dataclass(frozen=True, slots=True)
class NamespaceMetadata(UANode):
    """Namespace metadata node (``UA_NamespaceMetadata_*``)."""

    namespace_uri: str = field(default="", kw_only=True)
    version: str | None = field(default=None, kw_only=True)
    publication_date: str | None = field(default=None, kw_only=True)


NODE_CLASS_BY_XML_TAG: Mapping[str, NodeClass] = MappingProxyType(
    {
        "UAObject": NodeClass.OBJECT,
        "UAVariable": NodeClass.VARIABLE,
        "UAMethod": NodeClass.METHOD,
        "UAObjectType": NodeClass.OBJECT_TYPE,
        "UAVariableType": NodeClass.VARIABLE_TYPE,
        "UADataType": NodeClass.DATA_TYPE,
        "UAReferenceType": NodeClass.REFERENCE_TYPE,
        "UAView": NodeClass.VIEW,
        "UAInterface": NodeClass.INTERFACE,
    }
)


def is_placeholder(browse_name: str) -> bool:
    """Placeholder nodes carry ``_Placeholder`` in their browse name."""
    return "_Placeholder" in browse_name


def mandatory_level_of(node: UANode) -> MandatoryLevel:
    """Whether a node is mandatory per its modelling rule.

    Only an explicit ``Optional``/``OptionalPlaceholder`` declaration makes a node
    optional; the absence of a rule does not.  The OPC UA namespace itself declares no
    rules, so nodes from it are treated as mandatory unless they say otherwise — this
    keeps derived models consistent with their bases in every retention mode.
    """
    if node.modelling_rule in {ModellingRule.OPTIONAL, ModellingRule.OPTIONAL_PLACEHOLDER}:
        return MandatoryLevel.OPTIONAL
    return MandatoryLevel.MANDATORY


def referenced_identifiers(node: UANode) -> tuple[ExpandedNodeId, ...]:
    """Every identifier the serialised XML of this node points at.

    A NodeSet embeds identifiers in more places than ``<Reference>`` elements: the
    ``DataType`` and ``ParentNodeId`` attributes, ``MethodDeclarationId``, the type
    definition, the ``ReferenceType`` attribute of a reference, and the ``DataType`` of
    structure fields and union alternatives.  Export, validation and reporting all read
    this one list, so no embedded identifier can be overlooked.
    """
    found: list[ExpandedNodeId] = []
    for ref in node.references:
        found.append(ref.target)
        if ref.reference_type is not None:
            found.append(ref.reference_type)
    for attribute in ("data_type", "parent_node_id", "method_declaration_id", "type_definition"):
        value = getattr(node, attribute, None)
        if value is not None:
            found.append(value)
    definition = getattr(node, "definition", None)
    if isinstance(node, UADataType) and definition is not None:
        found.extend(field.data_type for field in definition.fields)
        found.extend(alternative.data_type for alternative in definition.union_alternatives)
    found.extend(identifier for _, identifier in node.value_dependencies)
    found.extend(identifier for _, identifier in node.value_identifiers)
    found.extend(permission.role_id for permission in node.role_permissions)
    return tuple(dict.fromkeys(found))
