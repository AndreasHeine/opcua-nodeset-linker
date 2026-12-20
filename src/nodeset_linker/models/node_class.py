"""Node categories of the OPC UA information model."""

from __future__ import annotations

from collections.abc import Mapping
from enum import Enum


class NodeClass(Enum):
    """The twelve node classes defined by OPC UA Part 3 (incl. ``UAInterface``)."""

    OBJECT = "Object"
    VARIABLE = "Variable"
    METHOD = "Method"
    OBJECT_TYPE = "ObjectType"
    VARIABLE_TYPE = "VariableType"
    DATA_TYPE = "DataType"
    REFERENCE_TYPE = "ReferenceType"
    VIEW = "View"
    INTERFACE = "Interface"

    @property
    def is_type(self) -> bool:
        return self in {
            NodeClass.OBJECT_TYPE,
            NodeClass.VARIABLE_TYPE,
            NodeClass.DATA_TYPE,
            NodeClass.REFERENCE_TYPE,
            NodeClass.INTERFACE,
        }

    @property
    def is_instance(self) -> bool:
        return self in {NodeClass.OBJECT, NodeClass.VARIABLE, NodeClass.METHOD, NodeClass.VIEW}


class NodeRole(Enum):
    """Semantic role a node plays inside the model.

    Derived from the node's own attributes, never from XML structure.  Roles drive
    retention and reporting.
    """

    ABSTRACT_TYPE = "abstract_type"
    BASE_TYPE = "base_type"
    STRUCTURE = "structure"
    ENUM = "enum"
    UNION = "union"
    OPTION_SET = "option_set"
    ENCODING = "encoding"
    INTERFACE = "interface"
    METHOD = "method"
    ARGUMENT = "argument"
    PLACEHOLDER = "placeholder"
    NAMESPACE_METADATA = "namespace_metadata"
    VIEW = "view"
    INSTANCE = "instance"
    TYPE_DEFINITION = "type_definition"

    @property
    def is_hard_dependency(self) -> bool:
        """Roles that OPC UA semantics require: they may never be dropped."""
        return self in {
            NodeRole.ABSTRACT_TYPE,
            NodeRole.BASE_TYPE,
            NodeRole.STRUCTURE,
            NodeRole.ENUM,
            NodeRole.UNION,
            NodeRole.OPTION_SET,
            NodeRole.ENCODING,
            NodeRole.INTERFACE,
            NodeRole.TYPE_DEFINITION,
            NodeRole.PLACEHOLDER,
        }

    @property
    def is_droppable(self) -> bool:
        """Roles a retention mode may drop: instances, arguments and views.

        A node with one of these roles is only kept because something references it; its
        own existence is not part of a type contract.  Types never belong here — dropping
        one would break inheritance, datatype or encoding chains.
        """
        return self in {NodeRole.INSTANCE, NodeRole.ARGUMENT, NodeRole.METHOD, NodeRole.VIEW}


class ModellingRule(Enum):
    """Modelling rules attached to instance/derived nodes."""

    MANDATORY = "Mandatory"
    MANDATORY_PLACEHOLDER = "MandatoryPlaceholder"
    OPTIONAL = "Optional"
    OPTIONAL_PLACEHOLDER = "OptionalPlaceholder"
    EXPOSES_ITS_ARRAY = "ExposesItsArray"
    NO_RULE = None


#: Table 21 of OPC 10000-3 §6.4.4.2: the ModellingRule an override may carry, given the
#: rule it overrides.  Constraints tighten, never loosen.  The same table governs a subtype
#: re-declaring an InstanceDeclaration (§6.4.4.2) and an instance used as an
#: InstanceDeclaration keeping or updating its declarations' rules (§6.4.4.3, Case 2).
#: Rules absent from this table (``NO_RULE``, ``ExposesItsArray``, vendor-defined rules) are
#: not decidable from it and must stay indeterminate rather than silently pass.
MODELLING_RULE_TIGHTENING: Mapping[ModellingRule, frozenset[ModellingRule]] = {
    ModellingRule.MANDATORY: frozenset({ModellingRule.MANDATORY}),
    ModellingRule.OPTIONAL: frozenset(
        {ModellingRule.OPTIONAL, ModellingRule.MANDATORY}
    ),
    ModellingRule.MANDATORY_PLACEHOLDER: frozenset(
        {ModellingRule.MANDATORY_PLACEHOLDER}
    ),
    ModellingRule.OPTIONAL_PLACEHOLDER: frozenset(
        {ModellingRule.OPTIONAL_PLACEHOLDER, ModellingRule.MANDATORY_PLACEHOLDER}
    ),
}
