"""Semantic validation of the reduced information model.

Validation runs on domain objects, never on XML: it checks that the *semantic* model is
correct after reduction.  Any error blocks export — an invalid NodeSet is never emitted.
"""

from __future__ import annotations

import base64
import math
import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any
from uuid import UUID

from nodeset_linker.graph.engine import forward_subtype_declarations
from nodeset_linker.models.identifiers import (
    UA_NAMESPACE_URI,
    ExpandedNodeId,
    NodeId,
    QualifiedName,
)
from nodeset_linker.models.namespace_metadata import (
    NAMESPACE_METADATA_TYPE_ID,
    marked_namespaces,
    metadata_objects,
)
from nodeset_linker.models.node import (
    EnumValue,
    Reference,
    StructureField,
    UADataType,
    UANode,
    UAVariable,
    UnionAlternative,
    referenced_identifiers,
)
from nodeset_linker.models.node_class import (
    MODELLING_RULE_TIGHTENING,
    ModellingRule,
    NodeClass,
    NodeRole,
)
from nodeset_linker.models.standard import STANDARD_DATA_TYPE_IDS
from nodeset_linker.models.version import is_semantic, normalized, version_precedes
from nodeset_linker.parser.nodeset import STANDARD_REFERENCE_TYPE_IDS
from nodeset_linker.repository.model import SemanticModel
from nodeset_linker.utils.errors import ParseError, ValidationError
from nodeset_linker.utils.xml import local_name, parse_fragment

#: The sole root ReferenceType without a HasSubtype supertype (Part 3 §5.3.3.3).
REFERENCE_TYPE_ROOT = ExpandedNodeId.local(NodeId.numeric_id(31), UA_NAMESPACE_URI)

# Standard root nodes for the type hierarchies. Interfaces are intentionally excluded:
# compatibility NodeSets can define independent interfaces as well as derived interfaces.
_TYPE_HIERARCHY_ROOTS = {
    NodeClass.OBJECT_TYPE: ExpandedNodeId.local(NodeId.numeric_id(58), UA_NAMESPACE_URI),
    NodeClass.VARIABLE_TYPE: ExpandedNodeId.local(NodeId.numeric_id(62), UA_NAMESPACE_URI),
    NodeClass.DATA_TYPE: ExpandedNodeId.local(NodeId.numeric_id(24), UA_NAMESPACE_URI),
}
_STANDARD_HIERARCHY_NODE_NUMBERS = frozenset({24, 31, 58, 62})

#: Standard encoding objects accepted as HasEncoding targets (OPC 10000-6).
DEFAULT_ENCODING_NAMES = frozenset({"Default Binary", "Default XML", "Default JSON"})

# Supported direct scalar encodings for the limited Value/DataType consistency pass.
_SCALAR_VALUE_TYPES: dict[int, tuple[str, int | None, int | None]] = {
    1: ("Boolean", None, None),
    2: ("SByte", -(2**7), 2**7 - 1),
    3: ("Byte", 0, 2**8 - 1),
    4: ("Int16", -(2**15), 2**15 - 1),
    5: ("UInt16", 0, 2**16 - 1),
    6: ("Int32", -(2**31), 2**31 - 1),
    7: ("UInt32", 0, 2**32 - 1),
    8: ("Int64", -(2**63), 2**63 - 1),
    9: ("UInt64", 0, 2**64 - 1),
    10: ("Float", None, None),
    11: ("Double", None, None),
    12: ("String", None, None),
    13: ("DateTime", None, None),
    14: ("Guid", None, None),
    15: ("ByteString", None, None),
    16: ("XmlElement", None, None),
    17: ("NodeId", None, None),
    18: ("ExpandedNodeId", None, None),
    19: ("StatusCode", None, None),
    20: ("QualifiedName", None, None),
    21: ("LocalizedText", None, None),
}
_STANDARD_DATA_TYPE_NUMBERS = frozenset({*STANDARD_DATA_TYPE_IDS.values(), 296})
_STANDARD_ENUMERATION_VALUES: dict[int, frozenset[int]] = {
    256: frozenset({0, 1, 2, 3}),  # IdType
}
_STANDARD_REFERENCE_TYPE_NUMBERS = frozenset(
    {
        31, 32, 33, 34, 35, 36, 37, 38, 39, 40, 41, 44, 45, 46, 47, 48, 49,
        51, 52, 53, 54, 56, 117, 129, 131, 3065, 9004, 9005, 9006, 15112, 17597,
        17603, 17604, 19814, 19815, 19816, 19817, 19818, 19819, 19846, 23562,
        24136, 24137,
    }
)
_ENUMERATION_VALUE_TYPE = ("Int32", -(2**31), 2**31 - 1)
_STANDARD_MODELLING_RULES = {
    78: "Mandatory",
    80: "Optional",
    83: "ExposesItsArray",
    11510: "MandatoryPlaceholder",
    11508: "OptionalPlaceholder",
}
#: Lineage anchors of the Part 3 §7 class constraints: GeneratesEvent targets must be
#: BaseEventType subtypes (§7.15/§7.16), HasInterface targets BaseInterfaceType subtypes,
#: and the DataTypeRefinement family (§7.24-§7.30) names BaseDataVariableType targets and
#: the DataTypeRefinementType/SubtypeRestrictionType refinement objects.
_BASE_EVENT_TYPE_ID = 2041
_BASE_INTERFACE_TYPE_ID = 17602
_BASE_DATA_VARIABLE_TYPE_ID = 63
_DATA_TYPE_REFINEMENT_TYPE_ID = 19820
_SUBTYPE_RESTRICTION_TYPE_ID = 19822
#: The Part 3 §7.22-§7.30 reference ids policed by ``_check_refinement_constraints``:
#: the DataTypeRefinement/SubtypeRestriction family plus HasStructuredComponent, which
#: rides along in the same pass.
_REFINEMENT_REFERENCE_NUMBERS = frozenset(
    {19814, 19815, 19816, 19817, 19818, 19819, 19846, 24136}
)
#: The Part 3 §7.17 event-source family: HasEventSource plus HasNotifier, which
#: §7.18 defines as its standard subtype.  The §7.17 hierarchy-loop rule
#: ("never be possible to return to a node") covers the whole family.
_HAS_EVENT_SOURCE_ID = 36
_EVENT_SOURCE_REFERENCE_NUMBERS = frozenset({_HAS_EVENT_SOURCE_ID, 48})
#: HasProperty — its Variable-target rule (§5.3.3.2) is inherited by declared
#: subtypes per §5.3.3.3(3).
_HAS_PROPERTY_ID = 46
#: The frozen target edition of the conformance scope (docs/conformance-scope.md §2.2):
#: OPC 10000-6 1.05.07, whose ModelVersion is the SemVer core 1.5.7.  A *stated* ModelVersion
#: beyond this core leaves the frozen scope, so the strict profile cannot vouch for it and
#: says so; a stated ModelVersion that reads as numeric but is not a SemanticVersionString
#: (older forms such as the corpus's ``1.3`` or ``1.0``) is judged per edition profile —
#: an error only against the pinned target text, otherwise visibly indeterminate.  The
#: display ``Version`` stays out of both decisions: F.2 marks it not intended for
#: programmatic comparison.
_FROZEN_TARGET_MODEL_VERSION = "1.5.7"
#: SymbolicName lexeme shared by OPC 10000-6 F.3 and the pinned UANodeSet XSD
#: ``SymbolicName`` simpleType: a letter, then letters, digits or underscores.
_SYMBOLIC_NAME_PATTERN = re.compile(r"[A-Za-z][A-Za-z0-9_]*")
#: NodeClasses that can be UAInstances; everything else is a type declaration.
_INSTANCE_NODE_CLASSES = frozenset(
    {NodeClass.OBJECT, NodeClass.VARIABLE, NodeClass.METHOD, NodeClass.VIEW}
)
_HIERARCHICAL_REFERENCE_NAMES = frozenset(
    {
        "HierarchicalReferences",
        "Organizes",
        "HasEventSource",
        "HasNotifier",
        "HasComponent",
        "HasProperty",
        "HasOrderedComponent",
        "HasSubStateMachine",
        "HasHistoricalConfiguration",
    }
)
_NAMESPACE_METADATA_PROPERTY_TYPES: dict[str, int] = {
    "NamespaceUri": 12,
    "NamespaceVersion": 12,
    "NamespacePublicationDate": 13,
    "IsNamespaceSubset": 1,
    "StaticNodeIdTypes": 256,
    "StaticNumericNodeIdRange": 291,
    "StaticStringNodeIdPattern": 12,
}


def _scalar_lexical_error(
    lexical: str,
    expected_tag: str,
    minimum: int | None,
    maximum: int | None,
) -> str | None:
    """Return a lexical/range diagnostic for a supported scalar, if invalid."""
    try:
        if expected_tag == "Boolean":
            if lexical not in {"true", "false", "1", "0"}:
                raise ValueError("expected true, false, 1, or 0")
        elif expected_tag in {"Float", "Double"}:
            number = float(lexical)
            if expected_tag == "Float" and math.isfinite(number) and abs(number) > 3.4028235e38:
                raise ValueError("value is outside the Float range")
        elif expected_tag == "DateTime":
            if "T" not in lexical:
                raise ValueError("expected an XML Schema dateTime with a T separator")
            datetime.fromisoformat(lexical.replace("Z", "+00:00"))
        elif expected_tag == "ByteString":
            base64.b64decode("".join(lexical.split()), validate=True)
        elif expected_tag != "String":
            number = int(lexical, 10)
            if minimum is not None and number < minimum:
                raise ValueError(f"value is below the minimum {minimum}")
            if maximum is not None and number > maximum:
                raise ValueError(f"value is above the maximum {maximum}")
    except ValueError as exc:
        return str(exc)
    return None


def _encoded_scalar_error(
    element: Any,
    expected_tag: str,
    minimum: int | None,
    maximum: int | None,
) -> str | None:
    """Check scalar encodings whose XML representation is not simple character data."""
    if element.get("{http://www.w3.org/2001/XMLSchema-instance}nil") == "true":
        return None
    children = {
        local_name(child.tag): child
        for child in element
        if isinstance(child.tag, str)
    }
    match expected_tag:
        case "Guid":
            string_element = children.get("String")
            text = (
                (string_element.text or "").strip()
                if string_element is not None
                else ""
            )
            try:
                UUID(text)
            except ValueError:
                return "expected a GUID String"
            return None
        case "NodeId" | "ExpandedNodeId":
            identifier = children.get("Identifier")
            if identifier is None:
                return "missing Identifier element"
            try:
                ExpandedNodeId.parse((identifier.text or "").strip())
            except ValueError:
                return "Identifier is not a valid NodeId"
            return None
        case "StatusCode":
            code = children.get("Code")
            if code is None:
                return None  # The omitted field has the default Good status code.
            return _scalar_lexical_error(
                (code.text or "").strip(), "UInt32", 0, 2**32 - 1
            )
        case "QualifiedName":
            namespace_index = children.get("NamespaceIndex")
            if namespace_index is not None:
                error = _scalar_lexical_error(
                    (namespace_index.text or "").strip(), "UInt16", 0, 2**16 - 1
                )
                if error is not None:
                    return error
            return None
        case "LocalizedText" | "XmlElement":
            return None  # Text is free-form; parse_fragment enforces XML well-formedness.
        case _:
            return _scalar_lexical_error(
                (element.text or "").strip(), expected_tag, minimum, maximum
            )


def _enum_value_text(value: EnumValue) -> tuple[object, ...]:
    """The text/identity fields an Enumeration subtype must preserve for a value."""
    return (
        value.name,
        value.display_name,
        value.description,
        value.display_names,
        value.descriptions,
    )


def _boolean_attribute(value: object) -> bool | None:
    """Parse the lexical Boolean forms accepted by XML Schema."""
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        match value.strip().lower():
            case "true" | "1":
                return True
            case "false" | "0":
                return False
    return None


def _unsigned_attribute(value: object) -> int | None:
    """Parse an XML UInt32 lexical value or a defaulted numeric attribute."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        parsed = value
    elif isinstance(value, str):
        try:
            parsed = int(value)
        except ValueError:
            return None
    else:
        return None
    return parsed if 0 <= parsed <= 4_294_967_295 else None


def _utc_datetime(value: str | None) -> datetime | None:
    """Read an XML DateTime for comparison, treating an omitted zone as UTC."""
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)

#: Namespace URIs / ModelUris whose declarations the document deliberately does not ship.
ExternalSet = frozenset[str]


@dataclass(slots=True)
class Finding:
    """One validation finding."""

    code: str
    message: str
    node_id: ExpandedNodeId | None = None

    def __str__(self) -> str:
        where = f" [{self.node_id}]" if self.node_id else ""
        return f"{self.code}: {self.message}{where}"


class ValidationState(StrEnum):
    """Result of the checks actually performed; indeterminate is never a pass."""

    PASS = "PASS"
    FAIL = "FAIL"
    WARNING = "WARNING"
    INDETERMINATE = "INDETERMINATE"


@dataclass(slots=True)
class ValidationReport:
    """Findings split into errors, warnings, and checks that are indeterminate."""

    errors: list[Finding] = field(default_factory=list)
    warnings: list[Finding] = field(default_factory=list)
    indeterminate: list[Finding] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        """Whether no blocking error was found; consult ``state`` for conformance status."""
        return not self.errors

    @property
    def state(self) -> ValidationState:
        """Distinguish success, failure, warnings, and checks lacking enough evidence."""
        if self.errors:
            return ValidationState.FAIL
        if self.indeterminate:
            return ValidationState.INDETERMINATE
        if self.warnings:
            return ValidationState.WARNING
        return ValidationState.PASS

    def summary(self) -> str:
        summary = f"{len(self.errors)} error(s), {len(self.warnings)} warning(s)"
        if self.indeterminate:
            summary += f", {len(self.indeterminate)} indeterminate check(s)"
        return summary


class SemanticValidator:
    """Checks the semantic invariants of a reduced model.

    ``source`` is the *unreduced* model.  With it, validation can also judge what the
    reduction did to whole namespaces (subset marking) instead of only what survived.

    ``external`` names the models whose declarations the document deliberately omits.
    A reference may then point outside this document — but *only* into a model listed
    here, and never into a namespace that was simply dropped by a retention rule.
    """

    def __init__(
        self,
        model: SemanticModel,
        source: SemanticModel | None = None,
        external: ExternalSet = frozenset(),
        model_version_required: bool | None = None,
    ) -> None:
        self._model = model
        self._source = source
        self._external = frozenset(external)
        self._model_version_required = model_version_required
        self._forward_bases = forward_subtype_declarations(model)
        self._method_signature_cache: dict[
            tuple[ExpandedNodeId, str],
            tuple[tuple[str, ExpandedNodeId, int, tuple[int, ...]], ...] | None,
        ] = {}
        self._hierarchical_parents: dict[ExpandedNodeId, set[ExpandedNodeId]] = {}
        self._hierarchical_parents_loaded = False
        self._standard_ancestor_cache: dict[ExpandedNodeId, tuple[int | None, bool]] = {}

    def validate(self) -> ValidationReport:
        self._method_signature_cache.clear()
        self._standard_ancestor_cache.clear()
        report = ValidationReport()
        self._check_reference_targets(report)
        self._check_modelling_rules(report)
        self._check_modelling_rule_overrides(report)
        self._check_reference_type_declarations(report)
        self._check_method_attributes(report)
        self._check_variable_access_levels(report)
        self._check_node_fields(report)
        self._check_type_definitions(report)
        self._check_value_rank_dimensions(report)
        self._check_datatype_references(report)
        self._check_data_type_definition_bases(report)
        self._check_enum_subtypes(report)
        self._check_datatype_definition_flags(report)
        self._check_datatype_field_flags(report)
        self._check_optionset_subtypes(report)
        self._check_value_datatypes(report)
        self._check_method_argument_values(report)
        self._check_method_declarations(report)
        self._check_method_references(report)
        self._check_property_references(report)
        self._check_reference_class_constraints(report)
        self._check_event_source_cycles(report)
        self._check_refinement_constraints(report)
        self._check_refinement_semantics(report)
        self._check_method_argument_descriptions(report)
        self._check_cardinality(report)
        self._check_model_metadata(report)
        self._check_model_versions(report)
        self._check_required_model_versions(report)
        self._check_reference_type_hierarchy(report)
        self._check_subtype_hierarchy(report)
        self._check_subtype_participants(report)
        self._check_encoding_references(report)
        self._check_namespace_links(report)
        self._check_namespace_subset_markers(report)
        self._check_external_dependencies(report)
        self._check_required_model_cycles(report)
        return report

    def _is_external(self, node_id: ExpandedNodeId) -> bool:
        """Whether an identifier lives in a model this document does not ship."""
        return node_id.namespace in self._external

    def _resolve(self, node_id: ExpandedNodeId) -> UANode | None:
        """A node of the reduced model, or of the source when the target is external.

        An externalized model that *was* loaded can still be checked: a datatype field
        pointing at it must point at a datatype, even though the declaration is not in
        the output.
        """
        node = self._model.get(node_id)
        if node is None and self._source is not None and self._is_external(node_id):
            return self._source.get(node_id)
        return node

    def _check_reference_targets(self, report: ValidationReport) -> None:
        for node in self._model.iter_nodes():
            for ref in node.references:
                if ref.target in self._model.nodes:
                    continue
                if (
                    ref.target.namespace == UA_NAMESPACE_URI
                    and ref.target.identifier.numeric in _STANDARD_HIERARCHY_NODE_NUMBERS
                ):
                    continue  # These standard hierarchy roots are defined by the UA model.
                if (
                    ref.type_name == "HasSubtype"
                    and ref.target.namespace == UA_NAMESPACE_URI
                    and ref.target.identifier.numeric in _STANDARD_DATA_TYPE_NUMBERS
                ):
                    continue  # Built-in DataType declarations may be omitted from reductions.
                if self._is_external(ref.target):
                    continue  # declared external: the consumer supplies that model
                report.errors.append(
                    Finding(
                        "REF_TARGET_MISSING",
                        f"reference {ref.type_name} points to unknown node {ref.target}",
                        node.node_id,
                    )
                )
            for _, target in node.value_dependencies:
                if target not in self._model.nodes and not self._is_external(target):
                    report.errors.append(
                        Finding("VALUE_DEPENDENCY_MISSING", f"value needs {target}", node.node_id)
                    )
            for permission in node.role_permissions:
                target = permission.role_id
                if target not in self._model.nodes and not self._is_external(target):
                    report.errors.append(
                        Finding(
                            "ROLE_PERMISSION_TARGET_MISSING",
                            f"RolePermission points to unknown role {target}",
                            node.node_id,
                        )
                    )
            if (
                node.method_declaration_id is not None
                and self._resolve(node.method_declaration_id) is None
                and not self._is_external(node.method_declaration_id)
            ):
                report.errors.append(
                    Finding(
                        "METHOD_DECLARATION_MISSING",
                        f"method declaration {node.method_declaration_id} was removed",
                        node.node_id,
                    )
                )
        shipped_namespaces = {node_id.namespace for node_id in self._model.nodes}
        for info in self._model.models.values():
            if info.namespace_uri not in shipped_namespaces:
                continue
            for permission in info.role_permissions:
                target = permission.role_id
                if target not in self._model.nodes and not self._is_external(target):
                    report.errors.append(
                        Finding(
                            "MODEL_ROLE_PERMISSION_TARGET_MISSING",
                            f"Model {info.namespace_uri} RolePermissions point to unknown "
                            f"role {target}",
                        )
                    )

    def _check_modelling_rules(self, report: ValidationReport) -> None:
        """Validate modelling rules without treating an absent rule as a declaration.

        Modelling rules belong to instances or placeholders in derived instance declarations.
        A rule on a type declaration is a semantic misuse. Placeholder rules must agree with
        the placeholder naming convention; this keeps the existing retention contract explicit.
        """
        for node in self._model.iter_nodes():
            for reference in node.references:
                if reference.type_name != "HasModellingRule":
                    continue
                target = self._resolve(reference.target)
                if target is None:
                    if self._is_external(reference.target):
                        report.indeterminate.append(
                            Finding(
                                "MODELLING_RULE_TARGET_INDETERMINATE",
                                f"HasModellingRule target {reference.target} is external "
                                "and unavailable",
                                node.node_id,
                            )
                        )
                    continue  # Missing non-external targets are reported centrally.
                if target.node_class is not NodeClass.OBJECT:
                    report.errors.append(
                        Finding(
                            "MODELLING_RULE_TARGET_CLASS_MISMATCH",
                            f"HasModellingRule target {reference.target} is "
                            f"{target.node_class.value}, not an Object",
                            node.node_id,
                        )
                    )
                    continue
                rule_number = reference.target.identifier.numeric
                standard_rule = (
                    target.node_id.namespace == UA_NAMESPACE_URI
                    and rule_number is not None
                    and _STANDARD_MODELLING_RULES.get(rule_number) == target.browse_name.name
                )
                if standard_rule:
                    continue
                if target.type_definition is None:
                    report.errors.append(
                        Finding(
                            "MODELLING_RULE_TARGET_TYPE_MISMATCH",
                            f"HasModellingRule target {reference.target} is not an instance "
                            "of ModellingRuleType",
                            node.node_id,
                        )
                    )
                    continue
                valid_rule_type = self._is_modelling_rule_type(target.type_definition, set())
                if valid_rule_type is None:
                    report.indeterminate.append(
                        Finding(
                            "MODELLING_RULE_TARGET_INDETERMINATE",
                            f"cannot determine whether {reference.target} is an instance "
                            "of ModellingRuleType",
                            node.node_id,
                        )
                    )
                elif not valid_rule_type:
                    report.errors.append(
                        Finding(
                            "MODELLING_RULE_TARGET_TYPE_MISMATCH",
                            f"HasModellingRule target {reference.target} is not an instance "
                            "of ModellingRuleType",
                            node.node_id,
                        )
                    )
            rule = node.modelling_rule
            if rule is ModellingRule.NO_RULE:
                continue
            if node.node_class.is_type:
                report.errors.append(
                    Finding(
                        "MODELLING_RULE_TYPE_NODE",
                        f"{node.browse_name.name} is a {node.node_class.value} type but declares "
                        f"modelling rule {rule.value}",
                        node.node_id,
                    )
                )

    def _is_modelling_rule_type(
        self, type_id: ExpandedNodeId, seen: set[ExpandedNodeId]
    ) -> bool | None:
        """Whether an ObjectType is ModellingRuleType or a subtype thereof."""
        if (
            type_id.namespace == UA_NAMESPACE_URI
            and type_id.identifier.numeric == 77
        ):
            return True
        if type_id in seen:
            return False
        seen.add(type_id)
        type_node = self._resolve(type_id)
        if type_node is None:
            return None if self._is_external(type_id) else False
        if type_node.node_class is not NodeClass.OBJECT_TYPE:
            return False
        unresolved = False
        for base_id in self._bases_of(type_node):
            result = self._is_modelling_rule_type(base_id, seen)
            if result is True:
                return True
            unresolved = unresolved or result is None
        return None if unresolved else False

    def _check_modelling_rule_overrides(self, report: ValidationReport) -> None:
        """Apply the tightening-only ModellingRule subtype table (Part 3 §6.4.4.2)."""
        children: dict[ExpandedNodeId, set[ExpandedNodeId]] = {}
        for node in self._model.iter_nodes():
            if node.parent_node_id is not None:
                children.setdefault(node.parent_node_id, set()).add(node.node_id)
            for reference in node.references:
                source_id, target_id = (
                    (node.node_id, reference.target)
                    if reference.is_forward
                    else (reference.target, node.node_id)
                )
                if self._is_hierarchical_reference(reference):
                    children.setdefault(source_id, set()).add(target_id)

        allowed_overrides = MODELLING_RULE_TIGHTENING

        def declarations(parent_id: ExpandedNodeId) -> dict[QualifiedName, list[UANode]]:
            result: dict[QualifiedName, list[UANode]] = {}
            for child_id in children.get(parent_id, set()):
                child = self._resolve(child_id)
                if child is not None:
                    result.setdefault(child.browse_name, []).append(child)
            return result

        for subtype in self._model.iter_nodes():
            if subtype.node_class not in {
                NodeClass.OBJECT_TYPE,
                NodeClass.VARIABLE_TYPE,
                NodeClass.INTERFACE,
            }:
                continue
            subtype_declarations = declarations(subtype.node_id)
            for base_id in self._bases_of(subtype):
                base = self._resolve(base_id)
                if base is None or base.node_class is not subtype.node_class:
                    continue
                for name, base_children in declarations(base_id).items():
                    subtype_children = subtype_declarations.get(name, [])
                    if len(base_children) != 1 or len(subtype_children) != 1:
                        continue  # Ambiguous declaration pairing is covered by other checks.
                    base_rule = base_children[0].modelling_rule
                    subtype_rule = subtype_children[0].modelling_rule
                    if base_rule is ModellingRule.NO_RULE:
                        continue
                    allowed = allowed_overrides.get(base_rule)
                    if allowed is None:
                        report.indeterminate.append(
                            Finding(
                                "MODELLING_RULE_OVERRIDE_INDETERMINATE",
                                f"override of {base_rule.value} on {name.name!r} is not "
                                "specified by the supported subtype table",
                                subtype_children[0].node_id,
                            )
                        )
                    elif subtype_rule not in allowed:
                        report.errors.append(
                            Finding(
                                "MODELLING_RULE_OVERRIDE_INVALID",
                                f"{subtype_rule.value or 'no rule'} on {name.name!r} cannot "
                                f"override {base_rule.value} from {base.browse_name.name}",
                                subtype_children[0].node_id,
                            )
                        )

    def _check_cardinality(self, report: ValidationReport) -> None:
        """Check node/dependency cardinalities that have unambiguous static semantics."""
        for node in self._model.iter_nodes():
            if node.node_class is NodeClass.OBJECT:
                type_definitions = [
                    reference
                    for reference in node.references
                    if reference.type_name == "HasTypeDefinition"
                ]
                if not type_definitions:
                    report.errors.append(
                        Finding(
                            "OBJECT_TYPE_DEFINITION_MISSING",
                            f"Object {node.browse_name.name} has no HasTypeDefinition",
                            node.node_id,
                        )
                    )
                elif len(type_definitions) > 1:
                    report.errors.append(
                        Finding(
                            "OBJECT_TYPE_DEFINITION_MULTIPLE",
                            f"Object {node.browse_name.name} has multiple HasTypeDefinition "
                            "references",
                            node.node_id,
                        )
                    )
            elif node.node_class is NodeClass.METHOD and any(
                reference.type_name == "HasTypeDefinition" for reference in node.references
            ):
                report.errors.append(
                    Finding(
                        "METHOD_TYPE_DEFINITION_FORBIDDEN",
                        f"Method {node.browse_name.name} may not use HasTypeDefinition: the "
                        "source must be an Object or Variable (Part 3 §7.13); "
                        "MethodDeclarationId may be specified instead",
                        node.node_id,
                    )
                )
            if (
                isinstance(node, UANode)
                and node.node_class is NodeClass.VARIABLE
                and node.role is not NodeRole.ARGUMENT
                and node.node_id.server_uri is None
            ):
                definitions = [
                    ref for ref in node.references if ref.type_name == "HasTypeDefinition"
                ]
                if not definitions:
                    report.errors.append(
                        Finding(
                            "VARIABLE_TYPE_DEFINITION_MISSING",
                            f"variable {node.browse_name.name} has no HasTypeDefinition",
                            node.node_id,
                        )
                    )
                elif len(definitions) > 1:
                    report.errors.append(
                        Finding(
                            "VARIABLE_TYPE_DEFINITION_MULTIPLE",
                            f"variable {node.browse_name.name} has multiple "
                            "HasTypeDefinition references",
                            node.node_id,
                        )
                    )

        for uri, _info in self._model.models.items():
            if uri != UA_NAMESPACE_URI and uri not in self._model.namespaces:
                report.errors.append(
                    Finding(
                        "MODEL_URI_NOT_DECLARED",
                        f"ModelUri {uri} is not declared in NamespaceUris",
                    )
                )

    def _check_method_references(self, report: ValidationReport) -> None:
        """Apply Part 3 §5.7.1 Method ownership and InstanceDeclaration rules."""
        component_sources: dict[ExpandedNodeId, set[ExpandedNodeId]] = {}
        for owner in self._model.iter_nodes():
            for reference in owner.references:
                if reference.type_name == "HasComponent" and reference.is_forward:
                    component_sources.setdefault(reference.target, set()).add(owner.node_id)

        for method in self._model.iter_nodes():
            if method.node_class is not NodeClass.METHOD:
                continue
            owners = set(component_sources.get(method.node_id, ()))
            owners.update(
                reference.target
                for reference in method.references
                if reference.type_name == "HasComponent" and not reference.is_forward
            )
            if not owners:
                report.errors.append(
                    Finding(
                        "METHOD_HASCOMPONENT_OWNER_MISSING",
                        f"Method {method.browse_name.name} is not the target of a HasComponent "
                        "Reference",
                        method.node_id,
                    )
                )
            for owner_id in owners:
                owner_node = self._resolve(owner_id)
                if owner_node is None:
                    if self._is_external(owner_id):
                        report.indeterminate.append(
                            Finding(
                                "METHOD_HASCOMPONENT_OWNER_INDETERMINATE",
                                f"HasComponent owner {owner_id} is external and unavailable",
                                method.node_id,
                            )
                        )
                    continue  # A non-external missing target is reported by reference validation.
                if owner_node.node_class not in {NodeClass.OBJECT, NodeClass.OBJECT_TYPE}:
                    report.errors.append(
                        Finding(
                            "METHOD_HASCOMPONENT_OWNER_CLASS_MISMATCH",
                            f"Method {method.browse_name.name} HasComponent owner is "
                            f"{owner_node.node_class.value}, not Object or ObjectType",
                            method.node_id,
                        )
                    )

            if not self._method_is_instance_declaration(method):
                continue
            children: dict[QualifiedName, set[ExpandedNodeId]] = {}
            unknown_reference_types: set[str] = set()
            for owner in self._model.iter_nodes():
                for reference in owner.references:
                    source_id, target_id = (
                        (owner.node_id, reference.target)
                        if reference.is_forward
                        else (reference.target, owner.node_id)
                    )
                    if source_id != method.node_id:
                        continue
                    hierarchical = self._is_hierarchical_reference(reference)
                    if hierarchical is None:
                        unknown_reference_types.add(
                            reference.type_name or str(reference.reference_type)
                        )
                        continue
                    if not hierarchical:
                        continue
                    target = self._resolve(target_id)
                    if target is not None:
                        children.setdefault(target.browse_name, set()).add(target_id)
            for name, targets in children.items():
                if len(targets) > 1:
                    report.errors.append(
                        Finding(
                            "METHOD_INSTANCE_DECLARATION_BROWSENAME_DUPLICATE",
                            f"Method {method.browse_name.name} has multiple forward hierarchical "
                            f"children named {name.name!r}",
                            method.node_id,
                        )
                    )
            if unknown_reference_types:
                report.indeterminate.append(
                    Finding(
                        "METHOD_INSTANCE_DECLARATION_CHILDREN_INDETERMINATE",
                            "cannot classify hierarchical child references of "
                            f"{method.browse_name.name}: "
                        + ", ".join(sorted(unknown_reference_types)),
                        method.node_id,
                    )
                )

    def _is_has_property_reference(self, reference: Reference) -> bool:
        """Whether the reference is HasProperty or a declared subtype of it.

        §5.3.3.2 names the Variable-target rule for HasProperty; §5.3.3.3(3)
        inherits it to subtypes.  A resolved vendor identifier is walked to its
        nearest standard ancestor; an undecidable lineage stays unverified here
        instead of guessing (the class-matrix inheritance check reports it).
        """
        if reference.type_name == "HasProperty":
            return True
        number = self._standard_reference_number(reference)
        if number is not None:
            return number == _HAS_PROPERTY_ID
        if reference.reference_type is not None:
            ancestor, _ = self._standard_ancestor(reference.reference_type)
            return ancestor == _HAS_PROPERTY_ID
        return False

    def _check_property_references(self, report: ValidationReport) -> None:
        """Properties are Variables and cannot source hierarchical references.

        §5.6.3 states Properties "shall not be the SourceNode of any hierarchical
        References", naming HasComponent and HasProperty; §5.6.2 repeats the
        HasComponent restriction for Properties; §7.3 extends the ban to every
        HierarchicalReferences subtype, which the walk below enforces.  The
        target rule follows HasProperty and its declared subtypes (§5.3.3.3(3)).
        """
        property_ids: set[ExpandedNodeId] = set()
        for owner in self._model.iter_nodes():
            for reference in owner.references:
                if not self._is_has_property_reference(reference):
                    continue
                target_id = reference.target if reference.is_forward else owner.node_id
                target = self._resolve(target_id)
                if target is None:
                    continue  # Missing/external targets are handled by reference validation.
                if target.node_class is not NodeClass.VARIABLE:
                    report.errors.append(
                        Finding(
                            "HASPROPERTY_TARGET_CLASS_MISMATCH",
                            f"HasProperty target {target_id} is {target.node_class.value}, "
                            "not Variable",
                            owner.node_id,
                        )
                    )
                    continue
                property_ids.add(target_id)

        for property_id in property_ids:
            property_node = self._resolve(property_id)
            if property_node is None or property_node.node_class is not NodeClass.VARIABLE:
                continue
            forbidden = [
                reference.type_name or str(reference.reference_type)
                for reference in property_node.references
                if reference.is_forward and self._is_hierarchical_reference(reference) is True
            ]
            for reference_type in forbidden:
                report.errors.append(
                    Finding(
                        "PROPERTY_HIERARCHICAL_SOURCE_FORBIDDEN",
                        f"Property {property_node.browse_name.name} may not be the source of "
                        f"{reference_type}",
                        property_id,
                    )
                )

    def _is_hierarchical_reference(self, reference: Reference) -> bool | None:
        """Resolve custom ReferenceTypes to HierarchicalReferences without guessing."""
        if reference.type_name in _HIERARCHICAL_REFERENCE_NAMES:
            return True
        root = ExpandedNodeId.local(NodeId.numeric_id(33), UA_NAMESPACE_URI)
        if reference.reference_type == root:
            return True
        if reference.reference_type is None:
            return None
        pending = [reference.reference_type]
        seen: set[ExpandedNodeId] = set()
        unknown = False
        while pending:
            type_id = pending.pop()
            if type_id == root:
                return True
            if type_id in seen:
                continue
            seen.add(type_id)
            reference_type = self._resolve(type_id)
            if reference_type is None:
                unknown = unknown or self._is_external(type_id)
                continue
            if reference_type.node_class is not NodeClass.REFERENCE_TYPE:
                continue
            pending.extend(self._bases_of(reference_type))
        return None if unknown else False

    def _standard_reference_number(self, reference: Reference) -> int | None:
        """The namespace-zero numeric id of a reference's type, when it is standard.

        Keying on the resolved identifier rather than the browse name keeps vendor
        ReferenceTypes that merely share a standard name out of the §7 checks; a
        resolved vendor identifier suppresses the name fallback.
        """
        reference_type = reference.reference_type
        if reference_type is not None:
            if (
                reference_type.namespace == UA_NAMESPACE_URI
                and reference_type.server_uri is None
                and reference_type.identifier.numeric is not None
            ):
                return reference_type.identifier.numeric
            return None
        if not reference.type_name:
            return None
        return STANDARD_REFERENCE_TYPE_IDS.get(reference.type_name)

    def _is_subtype_of_standard(
        self, type_id: ExpandedNodeId, standard_number: int
    ) -> bool | None:
        """Whether ``type_id`` is the standard type itself or a fully declared subtype.

        ``None`` means the walk cannot finish — a base is missing or external — so
        the caller must not claim conformance in either direction.
        """

        def is_standard(candidate: ExpandedNodeId) -> bool:
            return (
                candidate.namespace == UA_NAMESPACE_URI
                and candidate.server_uri is None
                and candidate.identifier.numeric == standard_number
            )

        if is_standard(type_id):
            return True
        seen: set[ExpandedNodeId] = set()
        pending = [type_id]
        unresolved = False
        while pending:
            current = pending.pop()
            if current in seen:
                continue
            seen.add(current)
            node = self._resolve(current)
            if node is None:
                unresolved = True
                continue
            for base in self._bases_of(node):
                if is_standard(base):
                    return True
                pending.append(base)
        return None if unresolved else False

    def _standard_ancestor(self, type_id: ExpandedNodeId) -> tuple[int | None, bool]:
        """The nearest standard ancestor of a declared ReferenceType, when decidable.

        Returns ``(number, undecidable)``: ``number`` is the namespace-zero numeric
        id of the nearest standard ancestor along the declared HasSubtype chain —
        §5.3.3.3(3) inherits NodeClass constraints to subtypes, so the §7 matrix
        polices a vendor ReferenceType through it.  ``undecidable`` marks a chain
        that cannot finish (a base is missing or external); a chain that ends at a
        declared non-standard ReferenceType without reaching namespace zero is an
        invalid hierarchy owned by the subtype checks and reports ``(None, False)``.
        """
        cached = self._standard_ancestor_cache.get(type_id)
        if cached is not None:
            return cached
        node = self._resolve(type_id)
        if node is None or node.node_class is not NodeClass.REFERENCE_TYPE:
            result: tuple[int | None, bool] = (None, False)
            self._standard_ancestor_cache[type_id] = result
            return result
        seen: set[ExpandedNodeId] = set()
        pending: list[ExpandedNodeId] = list(self._bases_of(node))
        undecidable = False
        number: int | None = None
        while pending and number is None:
            base_id = pending.pop()
            if base_id in seen:
                continue
            seen.add(base_id)
            if (
                base_id.namespace == UA_NAMESPACE_URI
                and base_id.server_uri is None
                and base_id.identifier.numeric is not None
            ):
                number = base_id.identifier.numeric
                break
            base = self._resolve(base_id)
            if base is None:
                undecidable = True
                continue
            pending.extend(self._bases_of(base))
        result = (number, undecidable and number is None)
        self._standard_ancestor_cache[type_id] = result
        return result

    def _policed_type_label(self, reference: Reference, number: int, inherited: bool) -> str:
        """The message label for a policed reference.

        An inherited constraint (§5.3.3.3(3)) is labelled with the vendor type's
        own name so the finding points at the written reference; the finding code
        still identifies the standard rule whose constraint is inherited.
        Otherwise the written name — or the standard id — is used.
        """
        if inherited and reference.reference_type is not None:
            vendor = self._resolve(reference.reference_type)
            return (
                reference.type_name
                or (
                    vendor.browse_name.name
                    if vendor is not None
                    else str(reference.reference_type)
                )
            )
        return reference.type_name or f"i={number}"

    def _report_event_notifier_source(
        self, report: ValidationReport, source: UANode, type_label: str
    ) -> None:
        """§7.17: an Object/View event source must set the SubscribeToEvents bit.

        The finding codes keep their historical Object prefix even for Views; a
        missing EventNotifier attribute follows the XSD default ``0``, which is
        indistinguishable from an explicit ``0``.
        """
        notifier = _unsigned_attribute(source.attributes.get("EventNotifier", "0"))
        if notifier is None:
            report.errors.append(
                Finding(
                    "OBJECT_EVENT_NOTIFIER_INVALID",
                    f"{source.node_class.value} {source.browse_name.name} EventNotifier "
                    "must be UInt32",
                    source.node_id,
                )
            )
        elif not notifier & 1:
            report.errors.append(
                Finding(
                    "OBJECT_EVENT_NOTIFIER_REQUIRED",
                    f"{source.node_class.value} {source.browse_name.name} needs "
                    f"SubscribeToEvents for {type_label}",
                    source.node_id,
                )
            )

    def _is_declared_under(self, node: UANode, ancestor: UANode) -> bool:
        """Whether ``node`` is hierarchically declared under ``ancestor``.

        The declaration edge may be written from either end — forward from the
        ancestor or reversed from the node itself — as official nodesets do.
        """
        for reference in node.references:
            if (
                not reference.is_forward
                and reference.target == ancestor.node_id
                and self._is_hierarchical_reference(reference) is True
            ):
                return True
        for reference in ancestor.references:
            if (
                reference.is_forward
                and reference.target == node.node_id
                and self._is_hierarchical_reference(reference) is True
            ):
                return True
        return False

    def _check_reference_class_constraints(self, report: ValidationReport) -> None:
        """Source/target NodeClass constraints of standard ReferenceTypes (Part 3 §7).

        The standard types are policed, keyed on their resolved namespace-zero
        identifier; §5.3.3.3(3) inherits NodeClass constraints to declared
        subtypes, so a vendor ReferenceType is policed through its nearest
        standard ancestor, and an ancestor walk that cannot finish leaves the
        inherited rules unverified (INDETERMINATE) instead of guessing.  A vendor
        identifier merely sharing a standard browse name stays out.  Endpoints
        that are missing or external are left to the reference checks instead of
        guessed here.  A class-mismatch finding is reported per written
        reference, so an edge a document writes from both ends can appear twice;
        only the attribute-based notifier-bit finding is deduplicated per source
        node.  The GeneratesEvent *source* rule is a warning: the pinned official
        MachineTool corpus itself sources it from Objects, so such a deviation
        stays visible without blocking the gate (§7.15, Phase 4 adjudication).
        """
        # The SubscribeToEvents bit is a node attribute, so the §7.17 source-bit
        # finding is reported once per source node and family member even when
        # the same edge is written from both ends.
        reported_notifier_sources: set[tuple[ExpandedNodeId, int]] = set()
        undecided_inheritance: dict[ExpandedNodeId, UANode] = {}
        for node in self._model.iter_nodes():
            for reference in node.references:
                source_id = node.node_id if reference.is_forward else reference.target
                target_id = reference.target if reference.is_forward else node.node_id
                # §7.3: no node may reference itself through a hierarchical reference.
                if source_id == target_id and self._is_hierarchical_reference(reference) is True:
                    report.errors.append(
                        Finding(
                            "HIERARCHICAL_SELF_REFERENCE",
                            f"{node.browse_name.name} references itself through "
                            f"{reference.type_name or reference.reference_type}",
                            node.node_id,
                        )
                    )
                number = self._standard_reference_number(reference)
                vendor_type_id = reference.reference_type
                inherited = False
                if number is None and vendor_type_id is not None:
                    # §5.3.3.3(3): NodeClass constraints are inherited by declared
                    # subtypes, so a vendor ReferenceType is policed through its
                    # nearest standard ancestor.
                    ancestor, undecidable = self._standard_ancestor(vendor_type_id)
                    if undecidable:
                        undecided_inheritance.setdefault(vendor_type_id, node)
                    elif ancestor is not None:
                        number, inherited = ancestor, True
                if number is None:
                    continue
                source = node if reference.is_forward else self._resolve(source_id)
                if source is not None and source.node_class is NodeClass.REFERENCE_TYPE:
                    continue  # REFTYPE_SOURCE_REFERENCE_FORBIDDEN owns ReferenceType sources.
                target = self._resolve(target_id)
                type_label = self._policed_type_label(reference, number, inherited)
                match number:
                    case 35:  # §7.11 Organizes: Object, ObjectType or View sources.
                        if source is not None and source.node_class not in {
                            NodeClass.OBJECT,
                            NodeClass.OBJECT_TYPE,
                            NodeClass.VIEW,
                        }:
                            report.errors.append(
                                Finding(
                                    "ORGANIZES_SOURCE_CLASS_MISMATCH",
                                    f"Organizes source {source.browse_name.name} is "
                                    f"{source.node_class.value}, not Object, ObjectType or View",
                                    node.node_id,
                                )
                            )
                    case 36 | 48:  # §7.17/§7.18 event-source family.
                        # Source rule (§7.17, which HasNotifier inherits): an
                        # Object/View with the SubscribeToEvents bit, or — for
                        # HasEventSource only — an ObjectType referencing an
                        # InstanceDeclaration it contains; §7.18 does not repeat
                        # the exception, so it scopes HasNotifier to Object
                        # Nodes.  HasNotifier additionally requires subscribing
                        # Object targets (§7.18).
                        if source is not None:
                            if source.node_class in {NodeClass.OBJECT, NodeClass.VIEW}:
                                if (
                                    source.node_id,
                                    number,
                                ) not in reported_notifier_sources:
                                    reported_notifier_sources.add(
                                        (source.node_id, number)
                                    )
                                    self._report_event_notifier_source(
                                        report, source, type_label
                                    )
                            elif source.node_class is NodeClass.OBJECT_TYPE:
                                # A dangling target stays with the reference
                                # checks instead of guessing the exception.
                                if number == 48 or (
                                    target is not None
                                    and not self._is_declared_under(target, source)
                                ):
                                    report.errors.append(
                                        Finding(
                                            "HASNOTIFIER_SOURCE_CLASS_MISMATCH"
                                            if number == 48
                                            else "HASEVENTSOURCE_SOURCE_CLASS_MISMATCH",
                                            f"{type_label} source "
                                            f"{source.browse_name.name} is an ObjectType; "
                                            "only Object or View sources with "
                                            "SubscribeToEvents may source it, or an "
                                            "ObjectType that references an "
                                            "InstanceDeclaration it contains",
                                            node.node_id,
                                        )
                                    )
                            else:
                                report.errors.append(
                                    Finding(
                                        "HASNOTIFIER_SOURCE_CLASS_MISMATCH"
                                        if number == 48
                                        else "HASEVENTSOURCE_SOURCE_CLASS_MISMATCH",
                                        f"{type_label} source "
                                        f"{source.browse_name.name} is "
                                        f"{source.node_class.value}; only Object or "
                                        "View sources with SubscribeToEvents may "
                                        "source it",
                                        node.node_id,
                                    )
                                )
                        if number == 48 and target is not None:
                            if target.node_class is not NodeClass.OBJECT:
                                report.errors.append(
                                    Finding(
                                        "HASNOTIFIER_TARGET_CLASS_MISMATCH",
                                        f"HasNotifier target {target_id} is "
                                        f"{target.node_class.value}, not Object",
                                        node.node_id,
                                    )
                                )
                            else:
                                notifier = _unsigned_attribute(
                                    target.attributes.get("EventNotifier", "0")
                                )
                                if notifier is None or not notifier & 1:
                                    report.errors.append(
                                        Finding(
                                            "HASNOTIFIER_TARGET_NOTIFIER_MISSING",
                                            f"HasNotifier target "
                                            f"{target.browse_name.name} needs SubscribeToEvents",
                                            node.node_id,
                                        )
                                    )
                    case 37:  # §7.12 HasModellingRule: instances, variables or methods.
                        # Standard rule references become node attributes in the parser;
                        # only vendor rule edges reach the graph here.
                        if source is not None and source.node_class not in {
                            NodeClass.OBJECT,
                            NodeClass.VARIABLE,
                            NodeClass.METHOD,
                        }:
                            report.errors.append(
                                Finding(
                                    "MODELLING_RULE_SOURCE_CLASS_MISMATCH",
                                    f"{source.node_class.value} {source.browse_name.name} cannot "
                                    "source HasModellingRule; only Object, Variable or Method "
                                    "nodes may",
                                    node.node_id,
                                )
                            )
                    case 38:  # §7.14 HasEncoding: a DataType sources its encodings.
                        if source is not None and source.node_class is not NodeClass.DATA_TYPE:
                            report.errors.append(
                                Finding(
                                    "HASENCODING_SOURCE_CLASS_MISMATCH",
                                    f"HasEncoding source {source.browse_name.name} is "
                                    f"{source.node_class.value}, not DataType",
                                    node.node_id,
                                )
                            )
                    case 40:  # §7.13 HasTypeDefinition: Object or Variable sources only.
                        # Type-node sources are reported by TYPEDEF_ON_TYPE_NODE_FORBIDDEN,
                        # Method sources by METHOD_TYPE_DEFINITION_FORBIDDEN; the parser
                        # backfills type names for standard ids, so those checks always own.
                        if (
                            source is not None
                            and source.node_class not in {NodeClass.OBJECT, NodeClass.VARIABLE}
                            and not source.node_class.is_type
                            and source.node_class is not NodeClass.METHOD
                        ):
                            report.errors.append(
                                Finding(
                                    "HASTYPEDEFINITION_SOURCE_CLASS_MISMATCH",
                                    f"HasTypeDefinition source {source.browse_name.name} is "
                                    f"{source.node_class.value}; only Object or Variable nodes "
                                    "may have a type definition",
                                    node.node_id,
                                )
                            )
                    case 41 | 3065:  # §7.15/§7.16 GeneratesEvent / AlwaysGeneratesEvent.
                        allowed_sources = (
                            {NodeClass.OBJECT_TYPE, NodeClass.VARIABLE_TYPE, NodeClass.METHOD}
                            if number == 41
                            else {NodeClass.METHOD}
                        )
                        if source is not None and source.node_class not in allowed_sources:
                            report.warnings.append(
                                Finding(
                                    "GENERATESEVENT_SOURCE_CLASS_DEVIATION",
                                    f"{source.node_class.value} {source.browse_name.name} sources "
                                    f"{type_label}; Part 3 §7.15/§7.16 expect "
                                    "ObjectType/VariableType/Method, or Method only for "
                                    "AlwaysGeneratesEvent",
                                    node.node_id,
                                )
                            )
                        if target is not None:
                            if target.node_class is not NodeClass.OBJECT_TYPE:
                                report.errors.append(
                                    Finding(
                                        "GENERATESEVENT_TARGET_CLASS_MISMATCH",
                                        f"{type_label} target {target_id} is "
                                        f"{target.node_class.value}, not an EventType ObjectType",
                                        node.node_id,
                                    )
                                )
                            else:
                                lineage = self._is_subtype_of_standard(
                                    target.node_id, _BASE_EVENT_TYPE_ID
                                )
                                if lineage is None:
                                    report.indeterminate.append(
                                        Finding(
                                            "GENERATESEVENT_TARGET_INDETERMINATE",
                                            f"cannot determine whether {target_id} is a "
                                            "BaseEventType subtype",
                                            node.node_id,
                                        )
                                    )
                                elif not lineage:
                                    report.errors.append(
                                        Finding(
                                            "GENERATESEVENT_TARGET_CLASS_MISMATCH",
                                            f"{type_label} target {target_id} is neither the "
                                            "BaseEventType nor a subtype",
                                            node.node_id,
                                        )
                                    )
                    case 47:  # §7.7 HasComponent composition rules.
                        if target is not None:
                            if target.node_class not in {
                                NodeClass.VARIABLE,
                                NodeClass.OBJECT,
                                NodeClass.METHOD,
                            }:
                                report.errors.append(
                                    Finding(
                                        "HASCOMPONENT_TARGET_CLASS_MISMATCH",
                                        f"HasComponent target {target_id} is "
                                        f"{target.node_class.value}, not Variable, Object or "
                                        "Method",
                                        node.node_id,
                                    )
                                )
                            elif target.node_class is not NodeClass.METHOD and source is not None:
                                # Method owners are policed by METHOD_HASCOMPONENT_OWNER_*.
                                allowed_sources = (
                                    {
                                        NodeClass.OBJECT,
                                        NodeClass.OBJECT_TYPE,
                                        NodeClass.VARIABLE,
                                        NodeClass.VARIABLE_TYPE,
                                    }
                                    if target.node_class is NodeClass.VARIABLE
                                    else {NodeClass.OBJECT, NodeClass.OBJECT_TYPE}
                                )
                                if source.node_class not in allowed_sources:
                                    report.errors.append(
                                        Finding(
                                            "HASCOMPONENT_SOURCE_CLASS_MISMATCH",
                                            f"HasComponent source {source.browse_name.name} is "
                                            f"{source.node_class.value}; a "
                                            f"{target.node_class.value} target requires "
                                            "Object/ObjectType/Variable/VariableType sources, "
                                            "Object/ObjectType sources otherwise",
                                            node.node_id,
                                        )
                                    )
                    case 17603:  # §7.19 HasInterface: Object/ObjectType sources, Interface
                        # or BaseInterfaceType-subtype ObjectTypes as targets.
                        if source is not None and source.node_class not in {
                            NodeClass.OBJECT,
                            NodeClass.OBJECT_TYPE,
                        }:
                            report.errors.append(
                                Finding(
                                    "HASINTERFACE_SOURCE_CLASS_MISMATCH",
                                    f"HasInterface source {source.browse_name.name} is "
                                    f"{source.node_class.value}; only Object or ObjectType nodes "
                                    "may have interfaces",
                                    node.node_id,
                                )
                            )
                        if target is not None:
                            if target.node_class is NodeClass.INTERFACE:
                                pass
                            elif target.node_class is NodeClass.OBJECT_TYPE:
                                base_interface = ExpandedNodeId.local(
                                    NodeId.numeric_id(_BASE_INTERFACE_TYPE_ID), UA_NAMESPACE_URI
                                )
                                if base_interface not in self._model.nodes:
                                    # The model never acknowledges the interface lineage
                                    # (no BaseInterfaceType declaration), so it cannot be
                                    # verified — say so instead of guessing.
                                    report.indeterminate.append(
                                        Finding(
                                            "HASINTERFACE_TARGET_INDETERMINATE",
                                            f"cannot verify the BaseInterfaceType lineage of "
                                            f"{target_id}: the model does not declare "
                                            "BaseInterfaceType",
                                            node.node_id,
                                        )
                                    )
                                else:
                                    lineage = self._is_subtype_of_standard(
                                        target.node_id, _BASE_INTERFACE_TYPE_ID
                                    )
                                    if lineage is None:
                                        report.indeterminate.append(
                                            Finding(
                                                "HASINTERFACE_TARGET_INDETERMINATE",
                                                f"cannot determine whether {target_id} is a "
                                                "BaseInterfaceType subtype",
                                                node.node_id,
                                            )
                                        )
                                    elif not lineage:
                                        report.errors.append(
                                            Finding(
                                                "HASINTERFACE_TARGET_CLASS_MISMATCH",
                                                f"HasInterface target {target_id} is an "
                                                "ObjectType that is neither the "
                                                "BaseInterfaceType nor a subtype",
                                                node.node_id,
                                            )
                                        )
                            else:
                                report.errors.append(
                                    Finding(
                                        "HASINTERFACE_TARGET_CLASS_MISMATCH",
                                        f"HasInterface target {target_id} is "
                                        f"{target.node_class.value}, not an Interface",
                                        node.node_id,
                                    )
                                )
                    case 17604:  # §7.20 HasAddIn: Object/ObjectType sources, Object targets.
                        if source is not None and source.node_class not in {
                            NodeClass.OBJECT,
                            NodeClass.OBJECT_TYPE,
                        }:
                            report.errors.append(
                                Finding(
                                    "HASADDIN_SOURCE_CLASS_MISMATCH",
                                    f"HasAddIn source {source.browse_name.name} is "
                                    f"{source.node_class.value}; only Object or ObjectType nodes "
                                    "may have add-ins",
                                    node.node_id,
                                )
                            )
                        if target is not None and target.node_class is not NodeClass.OBJECT:
                            report.errors.append(
                                Finding(
                                    "HASADDIN_TARGET_CLASS_MISMATCH",
                                    f"HasAddIn target {target_id} is "
                                    f"{target.node_class.value}, not Object",
                                    node.node_id,
                                )
                            )
                    case 23562:  # §7.21 IsDeprecated marks Object version markers.
                        if target is not None and target.node_class is not NodeClass.OBJECT:
                            report.errors.append(
                                Finding(
                                    "ISDEPRECATED_TARGET_CLASS_MISMATCH",
                                    f"IsDeprecated target {target_id} is "
                                    f"{target.node_class.value}, not Object",
                                    node.node_id,
                                )
                            )
                    case 24137:  # §7.23 AssociatedWith is symmetric between Objects.
                        for endpoint in (source, target):
                            if (
                                endpoint is not None
                                and endpoint.node_class is not NodeClass.OBJECT
                            ):
                                report.errors.append(
                                    Finding(
                                        "ASSOCIATEDWITH_CLASS_MISMATCH",
                                        f"AssociatedWith endpoint {endpoint.browse_name.name} is "
                                        f"{endpoint.node_class.value}; both ends must be Objects",
                                        node.node_id,
                                    )
                                )
        for type_id, holder in undecided_inheritance.items():
            report.indeterminate.append(
                Finding(
                    "SUBTYPE_CONSTRAINT_INDETERMINATE",
                    f"cannot determine whether {type_id} inherits the source/target class "
                    "rules of a standard ReferenceType — its HasSubtype lineage does not "
                    f"finish — so references of {holder.browse_name.name} stay unverified",
                    holder.node_id,
                )
            )

    def _check_event_source_cycles(self, report: ValidationReport) -> None:
        """Part 3 §7.17: the HasEventSource family must never loop.

        "Starting from Node A and only following References of the HasEventSource
        ReferenceType or of its subtypes it shall never be possible to return to
        A."  HasNotifier is the standard subtype (§7.18), so its edges join the
        same graph; vendor subtypes are discovered through the declared
        HasSubtype closure.  The same logical edge written from both ends counts
        once, dangling endpoints stay with the reference checks (a reference to
        a missing node cannot loop back), and a vendor ReferenceType whose base
        walk cannot finish leaves family membership undecided — that is reported
        as INDETERMINATE instead of a silent pass.
        """
        subtype_status: dict[ExpandedNodeId, bool | None] = {}
        for node in self._model.iter_nodes():
            if node.node_class is NodeClass.REFERENCE_TYPE:
                subtype_status[node.node_id] = self._is_subtype_of_standard(
                    node.node_id, _HAS_EVENT_SOURCE_ID
                )

        adjacency: dict[ExpandedNodeId, list[ExpandedNodeId]] = {}
        seen_pairs: set[tuple[ExpandedNodeId, ExpandedNodeId]] = set()
        undecided: dict[ExpandedNodeId, UANode] = {}
        for node in self._model.iter_nodes():
            for reference in node.references:
                number = self._standard_reference_number(reference)
                ref_type_id = reference.reference_type
                if number not in _EVENT_SOURCE_REFERENCE_NUMBERS:
                    if ref_type_id is None or ref_type_id not in subtype_status:
                        continue
                    status = subtype_status[ref_type_id]
                    if status is None:
                        undecided.setdefault(ref_type_id, node)
                        continue
                    if status is not True:
                        continue
                source_id = node.node_id if reference.is_forward else reference.target
                target_id = reference.target if reference.is_forward else node.node_id
                source = node if reference.is_forward else self._resolve(source_id)
                if source is None or source.node_class is NodeClass.REFERENCE_TYPE:
                    continue
                if (source_id, target_id) not in seen_pairs:
                    seen_pairs.add((source_id, target_id))
                    adjacency.setdefault(source_id, []).append(target_id)

        for type_id, holder in undecided.items():
            report.indeterminate.append(
                Finding(
                    "HASEVENTSOURCE_CYCLE_INDETERMINATE",
                    f"cannot determine whether {type_id} is a HasEventSource "
                    f"subtype, so the event-source cycle check cannot rule out a "
                    f"loop through references of {holder.browse_name.name}",
                    holder.node_id,
                )
            )

        active: list[ExpandedNodeId] = []
        active_positions: dict[ExpandedNodeId, int] = {}
        visited: set[ExpandedNodeId] = set()
        reported_cycles: set[frozenset[ExpandedNodeId]] = set()

        def visit(node_id: ExpandedNodeId) -> None:
            visited.add(node_id)
            active_positions[node_id] = len(active)
            active.append(node_id)
            for successor in adjacency.get(node_id, ()):
                if successor in active_positions:
                    cycle = [*active[active_positions[successor] :], successor]
                    cycle_nodes = frozenset(cycle[:-1])
                    if cycle_nodes not in reported_cycles:
                        reported_cycles.add(cycle_nodes)
                        report.errors.append(
                            Finding(
                                "HASEVENTSOURCE_CYCLE",
                                "HasEventSource references form a circular path: "
                                + " -> ".join(str(identifier) for identifier in cycle)
                                + "; Part 3 §7.17 forbids returning to a node",
                                cycle[0],
                            )
                        )
                elif successor not in visited:
                    visit(successor)
            active.pop()
            del active_positions[node_id]

        for start in adjacency:
            if start not in visited:
                visit(start)

    def _check_refinement_constraints(self, report: ValidationReport) -> None:
        """DataTypeRefinement/SubtypeRestriction constraints (Part 3 §7.22, §7.24-§7.30).

        Keyed on resolved namespace-zero identifiers like
        ``_check_reference_class_constraints``; §5.3.3.3(3) inherits the family's
        constraints to declared vendor subtypes, which share the cardinality and
        duplication namespace and are policed through their nearest standard
        ancestor.  Missing or external endpoints and ReferenceType sources stay
        with the reference checks; lineage verdicts that cannot finish report
        ``INDETERMINATE``.  The official 1.05 corpus writes the declaration edges
        of HasFieldDescription/AllowedSubtype *from the type node itself*
        (DataTypeRefinementType/SubtypeRestrictionType), so their Object-source rule
        accepts a correctly-typed ObjectType exactly as the GeneratesEvent source
        rule accepts ObjectType sources in the pinned MachineTool corpus.

        The value-bearing clauses of the family — the "identical DataType" rule of
        §7.24/§7.28, the field matching and optional-field conditions of
        §7.25-§7.27, the bound-DataType rule of §7.29 and the §7.22 exposure rules —
        are judged by ``_check_refinement_semantics``, which bridges these edges
        onto the parsed DataType definitions.  Field matching (``_matchable_members``)
        judges against the effective field set: a Structure's fields plus the fields
        its HasSubtype bases declare, the same inheritance the value check applies.
        """
        # §7.24/§7.28: a Variable that is used as InstanceDeclaration may not source a
        # refinement.  A declaration carries a ModellingRule or is hierarchically
        # declared under a type node — in either reference direction.
        declared_under_type: set[ExpandedNodeId] = set()
        for node in self._model.iter_nodes():
            for reference in node.references:
                if self._is_hierarchical_reference(reference) is not True:
                    continue
                if reference.is_forward:
                    if node.node_class.is_type:
                        declared_under_type.add(reference.target)
                else:
                    parent = self._resolve(reference.target)
                    if parent is not None and parent.node_class.is_type:
                        declared_under_type.add(node.node_id)

        # §7.24/§7.28 "at most one" and §7.25/§7.29 BrowseName duplication are
        # reference-graph facts.  The same logical edge written from both ends (once
        # forward, once reversed, as official nodesets do) counts once, so edges
        # deduplicate on their resolved (source, target) pair; a dangling endpoint
        # stays with the reference checks instead.
        seen_edges: set[tuple[int, ExpandedNodeId, ExpandedNodeId]] = set()
        source_counts: dict[tuple[int, ExpandedNodeId], int] = {}
        field_names: dict[tuple[ExpandedNodeId, str], set[ExpandedNodeId]] = {}
        subtype_names: dict[tuple[ExpandedNodeId, str], set[ExpandedNodeId]] = {}
        for node in self._model.iter_nodes():
            for reference in node.references:
                number = self._standard_reference_number(reference)
                if number is None and reference.reference_type is not None:
                    # §5.3.3.3(3): a vendor subtype inherits the family's
                    # constraints, so it shares the family's cardinality and
                    # duplication namespace; an undecidable lineage is already
                    # reported by the class-matrix inheritance check.
                    ancestor, _ = self._standard_ancestor(reference.reference_type)
                    if ancestor is not None and ancestor in _REFINEMENT_REFERENCE_NUMBERS:
                        number = ancestor
                if number is None or number not in _REFINEMENT_REFERENCE_NUMBERS:
                    continue
                source_id = node.node_id if reference.is_forward else reference.target
                target_id = reference.target if reference.is_forward else node.node_id
                source = node if reference.is_forward else self._resolve(source_id)
                if source is None or source.node_class is NodeClass.REFERENCE_TYPE:
                    continue
                if number in {19814, 19818}:
                    key = (number, source_id, target_id)
                    if key not in seen_edges:
                        seen_edges.add(key)
                        count_key = (number, source_id)
                        source_counts[count_key] = source_counts.get(count_key, 0) + 1
                elif number in {19815, 19816, 19817, 19819}:
                    target = self._resolve(target_id)
                    if target is None:
                        continue
                    names = (
                        field_names
                        if number in {19815, 19816, 19817}
                        else subtype_names
                    )
                    names.setdefault(
                        (source_id, target.browse_name.name), set()
                    ).add(target_id)

        for (number, source_id), count in source_counts.items():
            if count > 1:
                if number == 19814:
                    label, clause = "UsesDataTypeRefinement", "§7.24"
                else:
                    label, clause = "UsesSubtypeRestriction", "§7.28"
                report.errors.append(
                    Finding(
                        "REFINEMENT_SOURCE_CARDINALITY_EXCEEDED",
                        f"{source_id} sources {count} {label} references; Part 3 {clause} "
                        "allows at most one per source node",
                        source_id,
                    )
                )
        for names, family, clause in (
            (field_names, "HasFieldDescription", "§7.25"),
            (subtype_names, "AllowedSubtype", "§7.29"),
        ):
            for (source_id, browse_name), targets in names.items():
                if len(targets) > 1:
                    report.errors.append(
                        Finding(
                            "REFINEMENT_TARGET_BROWSENAME_DUPLICATE",
                            f"{source_id} references {len(targets)} Variables named "
                            f"{browse_name!r} via {family}; Part 3 {clause} forbids "
                            "duplicate BrowseNames from the same source",
                            source_id,
                        )
                    )

        for node in self._model.iter_nodes():
            for reference in node.references:
                number = self._standard_reference_number(reference)
                vendor_type_id = reference.reference_type
                inherited = False
                if number is None and vendor_type_id is not None:
                    # §5.3.3.3(3): a vendor subtype inherits the family's
                    # source/target constraints; an undecidable lineage is already
                    # reported by the class-matrix inheritance check.
                    ancestor, _ = self._standard_ancestor(vendor_type_id)
                    if ancestor is not None and ancestor in _REFINEMENT_REFERENCE_NUMBERS:
                        number, inherited = ancestor, True
                if number is None or number not in _REFINEMENT_REFERENCE_NUMBERS:
                    continue
                source_id = node.node_id if reference.is_forward else reference.target
                target_id = reference.target if reference.is_forward else node.node_id
                source = node if reference.is_forward else self._resolve(source_id)
                if source is not None and source.node_class is NodeClass.REFERENCE_TYPE:
                    continue  # REFTYPE_SOURCE_REFERENCE_FORBIDDEN owns ReferenceType sources.
                target = self._resolve(target_id)
                type_label = self._policed_type_label(reference, number, inherited)
                match number:
                    case 19814 | 19818:  # §7.24/§7.28: Variable sources, refinement Objects.
                        if number == 19814:
                            expected, expected_label = (
                                _DATA_TYPE_REFINEMENT_TYPE_ID,
                                "DataTypeRefinementType",
                            )
                        else:
                            expected, expected_label = (
                                _SUBTYPE_RESTRICTION_TYPE_ID,
                                "SubtypeRestrictionType",
                            )
                        if source is not None:
                            if source.node_class is not NodeClass.VARIABLE:
                                report.errors.append(
                                    Finding(
                                        "REFINEMENT_SOURCE_CLASS_MISMATCH",
                                        f"{type_label} source {source.browse_name.name} is "
                                        f"{source.node_class.value}; only Variables may use a "
                                        "refinement",
                                        node.node_id,
                                    )
                                )
                            elif (
                                source.modelling_rule is not ModellingRule.NO_RULE
                                or source.node_id in declared_under_type
                            ):
                                report.errors.append(
                                    Finding(
                                        "REFINEMENT_SOURCE_INSTANCE_DECLARATION",
                                        f"{type_label} source {source.browse_name.name} is an "
                                        "InstanceDeclaration; Part 3 §7.24/§7.28 forbid it as "
                                        "a refinement source",
                                        node.node_id,
                                    )
                                )
                        if target is not None:
                            self._report_refinement_object_target(
                                report, node, target, expected, expected_label, type_label
                            )
                    case 19815 | 19816 | 19817:  # §7.25-§7.27 HasFieldDescription family.
                        if source is not None:
                            self._report_refinement_type_source(
                                report,
                                node,
                                source,
                                _DATA_TYPE_REFINEMENT_TYPE_ID,
                                "DataTypeRefinementType",
                                type_label,
                            )
                        if target is not None:
                            self._report_refinement_variable_target(
                                report, node, target, type_label
                            )
                    case 19819:  # §7.29 AllowedSubtype: SubtypeRestriction sources.
                        if source is not None:
                            self._report_refinement_type_source(
                                report,
                                node,
                                source,
                                _SUBTYPE_RESTRICTION_TYPE_ID,
                                "SubtypeRestrictionType",
                                type_label,
                            )
                        if target is not None:
                            self._report_refinement_variable_target(
                                report, node, target, type_label
                            )
                    case 19846:  # §7.30 HasDataTypeRefinement: DataType sources.
                        if source is not None and source.node_class is not NodeClass.DATA_TYPE:
                            report.errors.append(
                                Finding(
                                    "REFINEMENT_SOURCE_CLASS_MISMATCH",
                                    f"HasDataTypeRefinement source {source.browse_name.name} is "
                                    f"{source.node_class.value}, not DataType",
                                    node.node_id,
                                )
                            )
                        if target is not None:
                            # §5.8.5.2/§5.8.6.1: the edge binds a refinement Object to
                            # the DataType it refines — either refinement type may be the
                            # target, so the lineage accepts both anchors.
                            self._report_refinement_binding_target(
                                report, node, target, type_label
                            )
                    case 24136:  # §7.22 HasStructuredComponent exposes structure fields.
                        if source is not None and source.node_class not in {
                            NodeClass.VARIABLE,
                            NodeClass.VARIABLE_TYPE,
                        }:
                            report.errors.append(
                                Finding(
                                    "HASSTRUCTUREDCOMPONENT_SOURCE_CLASS_MISMATCH",
                                    f"HasStructuredComponent source "
                                    f"{source.browse_name.name} is {source.node_class.value}; "
                                    "only Variables or VariableTypes with a Structure "
                                    "DataType may expose their fields",
                                    node.node_id,
                                )
                            )
                        if target is not None and target.node_class is not NodeClass.VARIABLE:
                            report.errors.append(
                                Finding(
                                    "HASSTRUCTUREDCOMPONENT_TARGET_CLASS_MISMATCH",
                                    f"HasStructuredComponent target {target_id} is "
                                    f"{target.node_class.value}, not a Variable",
                                    node.node_id,
                                )
                            )

    def _resolved_reference_number(self, reference: Reference) -> int | None:
        """The standard number of a reference's type, inherited through vendor subtypes.

        §5.3.3.3(3) inherits the §7 constraints to declared subtypes, so the semantic
        pass keys a vendor ReferenceType on its nearest standard ancestor just like
        the class-matrix pass; an undecidable lineage is already reported there.
        """
        number = self._standard_reference_number(reference)
        if number is None and reference.reference_type is not None:
            ancestor, _ = self._standard_ancestor(reference.reference_type)
            number = ancestor
        return number

    def _check_refinement_semantics(self, report: ValidationReport) -> None:
        """Value/structure semantics of the refinement family (Part 3 §7.22, §7.24-§7.29).

        ``_check_refinement_constraints`` judges the reference graph — source and
        target classes, cardinality, lineage.  This pass bridges the clauses that
        need the *values* behind those edges onto the parsed DataType definitions:
        §7.24/§7.28 require the using Variable to carry the refined DataType itself;
        §7.25-§7.27 match the HasFieldDescription targets against the fields of the
        refined DataType (name, same-or-subtype DataType, ValueRank,
        ArrayDimensions, optionality); §7.29 matches the AllowedSubtype targets
        against the bound DataType; §7.22 exposes structure fields or array entries
        of the source's DataType.

        The refined DataType of a refinement Object is the source of its
        HasDataTypeRefinement (i=19846) edge — §5.8.5.2/§5.8.6.1 bind "exactly one
        DataType Node", so more than one distinct binding fails and a missing
        binding leaves the dependent checks INDETERMINATE (a split document may ship
        the usage without the binding).  The §7.25 name matching ignores the
        BrowseName namespace, an operational override of the clause's same-namespace
        wording, as §5.8.5.2 matches fields by name.  The StructureType-conditional
        rows of Table 17, MaxStringLength on Variables, NoSubDataTypes and
        AccessLevelEx stay unchecked: the NodeSet instance format cannot carry
        StructureType and the parser retains neither attribute, so there is no
        evidence to judge against.
        """
        # §5.8.5.2/§5.8.6.1: the binding map.  The same edge written from both ends
        # counts once; a dangling, non-DataType or non-Object endpoint stays with
        # the class-matrix checks instead.
        refined_datatypes: dict[ExpandedNodeId, set[ExpandedNodeId]] = {}
        for node in self._model.iter_nodes():
            for reference in node.references:
                if self._resolved_reference_number(reference) != 19846:
                    continue
                source_id = node.node_id if reference.is_forward else reference.target
                target_id = reference.target if reference.is_forward else node.node_id
                source = node if reference.is_forward else self._resolve(source_id)
                target = self._resolve(target_id)
                if (
                    source is None
                    or source.node_class is not NodeClass.DATA_TYPE
                    or target is None
                    or target.node_class is not NodeClass.OBJECT
                ):
                    continue
                refined_datatypes.setdefault(target.node_id, set()).add(source.node_id)
        for object_id, datatype_ids in sorted(refined_datatypes.items()):
            if len(datatype_ids) > 1:
                report.errors.append(
                    Finding(
                        "REFINEMENT_DATATYPE_AMBIGUOUS",
                        f"refinement Object {object_id} is bound by HasDataTypeRefinement "
                        f"to {len(datatype_ids)} distinct DataTypes; Part 3 §5.8.5.2/§5.8.6.1 "
                        "allow exactly one",
                        object_id,
                    )
                )

        # §7.24/§7.28: the Variable that uses a refinement carries the refined
        # DataType itself — an exact NodeId comparison; the clause names the
        # identical DataType, so a subtype of it does not satisfy the rule.
        for number, clause in ((19814, "§7.24"), (19818, "§7.28")):
            seen_uses: set[tuple[ExpandedNodeId, ExpandedNodeId]] = set()
            for node in self._model.iter_nodes():
                for reference in node.references:
                    if self._resolved_reference_number(reference) != number:
                        continue
                    source_id = node.node_id if reference.is_forward else reference.target
                    target_id = reference.target if reference.is_forward else node.node_id
                    if (source_id, target_id) in seen_uses:
                        continue
                    seen_uses.add((source_id, target_id))
                    source = node if reference.is_forward else self._resolve(source_id)
                    target = self._resolve(target_id)
                    if (
                        not isinstance(source, UAVariable)
                        or target is None
                        or target.node_class is not NodeClass.OBJECT
                    ):
                        continue  # class mismatches stay with the reference-graph pass
                    bindings = refined_datatypes.get(target.node_id, set())
                    if len(bindings) > 1:
                        continue  # the ambiguous binding is already reported
                    if not bindings:
                        report.indeterminate.append(
                            Finding(
                                "REFINEMENT_DATATYPE_INDETERMINATE",
                                f"{source_id} uses the refinement {target_id}, but no "
                                "HasDataTypeRefinement edge binds it to a DataType; "
                                f"Part 3 {clause} cannot be confirmed without the refined "
                                "DataType",
                                source_id,
                            )
                        )
                        continue
                    refined_id = next(iter(bindings))
                    if source.data_type is None:
                        report.indeterminate.append(
                            Finding(
                                "REFINEMENT_DATATYPE_INDETERMINATE",
                                f"{source_id} declares no DataType; Part 3 {clause} "
                                f"requires it to be the refined DataType {refined_id}",
                                source_id,
                            )
                        )
                        continue
                    if source.data_type != refined_id:
                        report.errors.append(
                            Finding(
                                "REFINEMENT_DATATYPE_MISMATCH",
                                f"{source_id} carries DataType {source.data_type}, but the "
                                f"refinement {target_id} refines {refined_id}; Part 3 "
                                f"{clause} requires the identical DataType",
                                source_id,
                            )
                        )

        self._check_refinement_field_semantics(report, refined_datatypes)
        self._check_structured_component_semantics(report)

    def _check_refinement_field_semantics(
        self,
        report: ValidationReport,
        refined_datatypes: dict[ExpandedNodeId, set[ExpandedNodeId]],
    ) -> None:
        """§7.25-§7.27/§7.29: declared targets matched against the refined DataType.

        A type declaration (ObjectType source) without a binding carries no refined
        DataType — the pinned official corpus writes these declaration edges from the
        type node itself — and stays an unjudged skip; an instance (Object) source
        without one reports INDETERMINATE instead of silently passing.
        """
        seen: set[tuple[int, ExpandedNodeId, ExpandedNodeId]] = set()
        for node in self._model.iter_nodes():
            for reference in node.references:
                number = self._resolved_reference_number(reference)
                if number not in {19815, 19816, 19817, 19819}:
                    continue
                source_id = node.node_id if reference.is_forward else reference.target
                target_id = reference.target if reference.is_forward else node.node_id
                if (number, source_id, target_id) in seen:
                    continue
                seen.add((number, source_id, target_id))
                source = node if reference.is_forward else self._resolve(source_id)
                target = self._resolve(target_id)
                if source is None or target is None:
                    continue  # dangling endpoints stay with the reference checks
                if source.node_class is NodeClass.OBJECT_TYPE:
                    if source.node_id not in refined_datatypes:
                        continue  # a type declaration without a binding: nothing to match
                elif source.node_class is NodeClass.OBJECT:
                    if source.node_id not in refined_datatypes:
                        if number == 19819:
                            report.indeterminate.append(
                                Finding(
                                    "REFINEMENT_SUBTYPE_INDETERMINATE",
                                    f"{source_id} is a SubtypeRestriction instance, but no "
                                    "HasDataTypeRefinement edge binds it to a DataType; "
                                    "Part 3 §7.29 cannot be confirmed",
                                    source_id,
                                )
                            )
                        else:
                            report.indeterminate.append(
                                Finding(
                                    "REFINEMENT_FIELDS_INDETERMINATE",
                                    f"{source_id} is a refinement instance, but no "
                                    "HasDataTypeRefinement edge binds it to a DataType; "
                                    "Part 3 §7.25 cannot match the declared fields",
                                    source_id,
                                )
                            )
                        continue
                else:
                    continue  # the source class matrix owns other classes
                bindings = refined_datatypes[source.node_id]
                if len(bindings) > 1:
                    continue  # the ambiguous binding is already reported
                refined = self._resolve(next(iter(bindings)))
                if not isinstance(refined, UADataType):
                    continue  # unreachable: the map is built from resolved DataType nodes
                if number == 19819:
                    # §7.29/§5.8.6.1: the target's DataType is the bound DataType or
                    # a subtype of it; the user-side ValueRank/ArrayDimensions
                    # compatibility rule stays a documented gap.
                    if not isinstance(target, UAVariable):
                        continue  # the target class matrix owns non-Variables
                    if target.data_type is None:
                        report.indeterminate.append(
                            Finding(
                                "REFINEMENT_SUBTYPE_INDETERMINATE",
                                f"{target_id} declares no DataType; Part 3 §7.29 cannot "
                                f"compare it with the DataType {refined.node_id} bound to "
                                f"{source_id}",
                                target_id,
                            )
                        )
                        continue
                    if self._is_external(target.data_type):
                        continue  # external endpoints stay with the reference checks
                    verdict = self._is_subtype_of_data_type(target.data_type, refined.node_id)
                    if verdict is False:
                        report.errors.append(
                            Finding(
                                "REFINEMENT_SUBTYPE_DATATYPE_MISMATCH",
                                f"{target_id} carries DataType {target.data_type}, neither "
                                f"the DataType {refined.node_id} bound to {source_id} nor a "
                                "subtype of it (Part 3 §7.29)",
                                target_id,
                            )
                        )
                    elif verdict is None:
                        report.indeterminate.append(
                            Finding(
                                "REFINEMENT_SUBTYPE_INDETERMINATE",
                                f"cannot determine whether {target.data_type} is a subtype "
                                f"of the DataType {refined.node_id} bound to {source_id}",
                                target_id,
                            )
                        )
                    continue
                definition = refined.definition
                resolved = self._matchable_members(refined)
                if resolved is None or definition is None:
                    reason = (
                        "carries no DataTypeDefinition"
                        if definition is None
                        else f"is a {definition.kind} definition"
                    )
                    report.indeterminate.append(
                        Finding(
                            "REFINEMENT_FIELDS_INDETERMINATE",
                            f"the DataType {refined.node_id} bound to {source_id} {reason}; "
                            "Part 3 §7.25 cannot match the declared fields against a "
                            "structure or union",
                            source_id,
                        )
                    )
                    continue
                members, undecidable_tail = resolved
                if not isinstance(target, UAVariable):
                    continue  # the target class matrix owns non-Variables
                # §7.26: a union has no optional fields to make mandatory.
                if number == 19816 and definition.kind == "Union":
                    report.errors.append(
                        Finding(
                            "REFINEMENT_MANDATORY_ON_UNION_FORBIDDEN",
                            f"{source_id} marks a field of the union {refined.node_id} "
                            "mandatory; Part 3 §7.26 forbids HasFieldDescriptionSetMandatory "
                            "on unions",
                            source_id,
                        )
                    )
                field = next((m for m in members if m.name == target.browse_name.name), None)
                if field is None:
                    if undecidable_tail:
                        report.indeterminate.append(
                            Finding(
                                "REFINEMENT_FIELDS_INDETERMINATE",
                                f"{target_id} names {target.browse_name.name!r}, but the "
                                f"DataType {refined.node_id} bound to {source_id} carries "
                                "no such field among the certain ones and its base lineage "
                                "cannot finish (Part 3 §7.25)",
                                target_id,
                            )
                        )
                    else:
                        report.errors.append(
                            Finding(
                                "REFINEMENT_FIELD_NAME_MISMATCH",
                                f"{target_id} is declared as a field of the refinement "
                                f"{source_id}, but the refined DataType {refined.node_id} has "
                                f"no field named {target.browse_name.name!r} (Part 3 §7.25)",
                                source_id,
                            )
                        )
                    continue
                if number == 19816 and not field.is_optional:
                    report.errors.append(
                        Finding(
                            "REFINEMENT_MANDATORY_FIELD_NOT_OPTIONAL",
                            f"{source_id} makes the field {field.name!r} of "
                            f"{refined.node_id} mandatory, but the field is not optional; "
                            "Part 3 §7.26 applies to optional fields only",
                            source_id,
                        )
                    )
                if number == 19817 and not field.is_optional:
                    report.errors.append(
                        Finding(
                            "REFINEMENT_DISABLED_FIELD_NOT_OPTIONAL",
                            f"{source_id} disables the field {field.name!r} of "
                            f"{refined.node_id}, but the field is not optional; Part 3 "
                            "§7.27 applies to optional fields only",
                            source_id,
                        )
                    )
                # §7.25/Table 17: the target's DataType is the field's DataType or a
                # subtype of it; ValueRank and ArrayDimensions must match (a field
                # without ArrayDimensions leaves the Variable's dimensions free).
                if target.data_type is None:
                    report.indeterminate.append(
                        Finding(
                            "REFINEMENT_FIELDS_INDETERMINATE",
                            f"{target_id} declares no DataType; Part 3 §7.25 cannot "
                            f"compare it with the field {field.name!r} of "
                            f"{refined.node_id}",
                            target_id,
                        )
                    )
                elif self._is_external(target.data_type) or self._is_external(field.data_type):
                    pass  # external endpoints stay with the reference checks
                else:
                    verdict = self._is_subtype_of_data_type(target.data_type, field.data_type)
                    if verdict is False:
                        report.errors.append(
                            Finding(
                                "REFINEMENT_FIELD_DATATYPE_MISMATCH",
                                f"{target_id} carries DataType {target.data_type}, neither "
                                f"the field {field.name!r} DataType {field.data_type} nor a "
                                "subtype of it (Part 3 §7.25)",
                                target_id,
                            )
                        )
                    elif verdict is None:
                        report.indeterminate.append(
                            Finding(
                                "REFINEMENT_FIELDS_INDETERMINATE",
                                f"cannot determine whether {target.data_type} is a subtype "
                                f"of the field {field.name!r} DataType {field.data_type}",
                                target_id,
                            )
                        )
                target_rank = -1 if target.value_rank is None else target.value_rank
                field_rank = (
                    -1 if field.metadata.value_rank is None else field.metadata.value_rank
                )
                if target_rank != field_rank:
                    report.errors.append(
                        Finding(
                            "REFINEMENT_FIELD_VALUE_RANK_MISMATCH",
                            f"{target_id} has ValueRank {target_rank}, but the field "
                            f"{field.name!r} of {refined.node_id} has ValueRank "
                            f"{field_rank}; Part 3 §7.25 requires them to match",
                            target_id,
                        )
                    )
                if (
                    field.metadata.array_dimensions
                    and tuple(target.array_dimensions) != field.metadata.array_dimensions
                ):
                    report.errors.append(
                        Finding(
                            "REFINEMENT_FIELD_ARRAY_DIMENSIONS_MISMATCH",
                            f"{target_id} has ArrayDimensions "
                            f"{tuple(target.array_dimensions)!r}, but the field "
                            f"{field.name!r} of {refined.node_id} has "
                            f"{field.metadata.array_dimensions!r}; Part 3 §7.25 requires "
                            "them to match dimension by dimension",
                            target_id,
                        )
                    )

    def _matchable_members(
        self, refined: UADataType
    ) -> tuple[Sequence[StructureField | UnionAlternative], bool] | None:
        """The members §7.22.1/§7.25 match targets against, with an inheritance tail.

        Returns ``(members, undecidable_tail)``, or None when the DataType
        carries no matchable members at all (no definition, or a kind outside
        Structure/Union — the caller words the missing evidence).  A
        Structure's field set is its own fields plus the fields its HasSubtype
        bases declare; the own fields are certain either way, and
        ``undecidable_tail`` marks a base lineage that cannot finish, so a
        target name the certain fields do not carry stays INDETERMINATE
        instead of an error.  A union contributes its own alternatives and has
        no inheritance tail.
        """
        definition = refined.definition
        if definition is None:
            return None
        if definition.kind == "Union":
            return tuple(definition.union_alternatives), False
        if definition.kind != "Structure":
            return None
        fields, tail = self._effective_structure_fields(refined, set())
        return tuple(fields), tail

    def _effective_structure_fields(
        self, data_type: UADataType, seen: set[ExpandedNodeId]
    ) -> tuple[list[StructureField], bool]:
        """(fields, undecidable tail): a Structure's fields, inherited bases included.

        Structure fields are inherited along HasSubtype — the value check
        collects them the same way.  A base that resolves to a Structure
        contributes its fields recursively; a base without a Structure
        definition contributes nothing.  An unresolvable base marks the tail
        when its namespace is a declared external dependency; the standard
        space — a namespace-zero base the document need not ship, such as the
        Structure/BaseDataType roots — contributes nothing instead (documented
        limitation: a subtype of a fielded standard structure validated
        without the core nodeset).  A cycle or the depth bound also marks the
        tail.
        """
        if data_type.node_id in seen or len(seen) >= 16:
            return [], True
        seen.add(data_type.node_id)
        fields: list[StructureField] = []
        tail = False
        for base_id in self._bases_of(data_type):
            base = self._resolve(base_id)
            if base is None:
                if base_id.namespace == UA_NAMESPACE_URI and base_id.server_uri is None:
                    continue  # standard space; the roots carry no fields
                if base_id.namespace in self._external:
                    tail = True
                continue  # dangling: the reference checks own it
            if (
                isinstance(base, UADataType)
                and base.definition is not None
                and base.definition.kind == "Structure"
            ):
                inherited, base_tail = self._effective_structure_fields(base, seen)
                fields.extend(inherited)
                tail = tail or base_tail
        if data_type.definition is not None:
            fields.extend(data_type.definition.fields)
        return fields, tail

    def _check_structured_component_semantics(self, report: ValidationReport) -> None:
        """§7.22: what a HasStructuredComponent target exposes about its source.

        A scalar source (ValueRank -1) exposes structure fields: the target's
        BrowseName is the field name and its DataType and ValueRank equal the
        field's exactly (§7.22.1).  The field set is the DataType's effective
        one — a Structure's fields include the fields its HasSubtype bases
        declare (``_effective_structure_fields``); a base lineage that cannot
        finish leaves a name the certain fields do not carry INDETERMINATE
        instead of an error.  An array source (ValueRank > 0) exposes its
        entries as ``<Source>[dim]…`` subvariables, one bracket group per
        dimension (§7.22.2) — a naming rule the source's own DataType cannot
        affect.  Any other rank, or — for a scalar source — a missing DataType
        or missing structure definition, leaves the exposure unjudged
        (INDETERMINATE).
        """
        seen: set[tuple[ExpandedNodeId, ExpandedNodeId]] = set()
        for node in self._model.iter_nodes():
            for reference in node.references:
                if self._resolved_reference_number(reference) != 24136:
                    continue
                source_id = node.node_id if reference.is_forward else reference.target
                target_id = reference.target if reference.is_forward else node.node_id
                if (source_id, target_id) in seen:
                    continue
                seen.add((source_id, target_id))
                source = node if reference.is_forward else self._resolve(source_id)
                target = self._resolve(target_id)
                if source is None or target is None:
                    continue  # dangling endpoints stay with the reference checks
                if source.node_class not in {NodeClass.VARIABLE, NodeClass.VARIABLE_TYPE}:
                    continue  # the source class matrix owns other classes
                if not isinstance(target, UAVariable):
                    continue  # the target class matrix owns non-Variables
                rank_raw: int | None = getattr(source, "value_rank", None)
                rank = -1 if rank_raw is None else rank_raw
                data_type: ExpandedNodeId | None = getattr(source, "data_type", None)
                if rank > 0:
                    # §7.22.2: array-entry exposure follows the naming convention;
                    # the entries' own DataType/ValueRank and the source's DataType
                    # stay unchecked (documented gap).
                    if not _array_component_name(
                        source.browse_name.name, target.browse_name.name, rank
                    ):
                        report.errors.append(
                            Finding(
                                "HASSTRUCTUREDCOMPONENT_FIELD_MISMATCH",
                                f"{target_id} exposes an entry of the array {source_id}, "
                                f"but its BrowseName {target.browse_name.name!r} does not "
                                f"follow <{source.browse_name.name}>[dim] with {rank} "
                                "dimension group(s) (Part 3 §7.22.2)",
                                target_id,
                            )
                        )
                    continue
                if rank != -1:
                    report.indeterminate.append(
                        Finding(
                            "HASSTRUCTUREDCOMPONENT_INDETERMINATE",
                            f"{source_id} has ValueRank {rank}; Part 3 §7.22 distinguishes "
                            "field exposure (scalar) from entry exposure (array) only for "
                            "a scalar (-1) or array (>0) rank",
                            source_id,
                        )
                    )
                    continue
                # §7.22.1: scalar field exposure — DataType and ValueRank must equal
                # the field's exactly (ArrayDimensions matching is a §7.25 rule).
                if data_type is None:
                    report.indeterminate.append(
                        Finding(
                            "HASSTRUCTUREDCOMPONENT_INDETERMINATE",
                            f"{source_id} declares no DataType; Part 3 §7.22 cannot match "
                            "the exposed components against a structure definition",
                            source_id,
                        )
                    )
                    continue
                if self._is_external(data_type):
                    continue  # external endpoints stay with the reference checks
                refined = self._resolve(data_type)
                resolved = (
                    self._matchable_members(refined)
                    if isinstance(refined, UADataType)
                    else None
                )
                if resolved is None:
                    report.indeterminate.append(
                        Finding(
                            "HASSTRUCTUREDCOMPONENT_INDETERMINATE",
                            f"the DataType {data_type} of {source_id} carries no structure "
                            "or union definition; Part 3 §7.22.1 cannot match the exposed "
                            "fields",
                            source_id,
                        )
                    )
                    continue
                members, undecidable_tail = resolved
                field = next((m for m in members if m.name == target.browse_name.name), None)
                if field is None:
                    if undecidable_tail:
                        report.indeterminate.append(
                            Finding(
                                "HASSTRUCTUREDCOMPONENT_INDETERMINATE",
                                f"{target_id} names {target.browse_name.name!r}, but the "
                                f"DataType {data_type} of {source_id} carries no such field "
                                "among the certain ones and its base lineage cannot finish "
                                "(Part 3 §7.22.1)",
                                target_id,
                            )
                        )
                    else:
                        report.errors.append(
                            Finding(
                                "HASSTRUCTUREDCOMPONENT_FIELD_MISMATCH",
                                f"{target_id} is exposed as a structured component of "
                                f"{source_id}, but the DataType {data_type} has no field named "
                                f"{target.browse_name.name!r} (Part 3 §7.22.1)",
                                target_id,
                            )
                        )
                    continue
                if target.data_type is None:
                    report.indeterminate.append(
                        Finding(
                            "HASSTRUCTUREDCOMPONENT_INDETERMINATE",
                            f"{target_id} declares no DataType; Part 3 §7.22.1 cannot "
                            f"compare it with the field {field.name!r} of {data_type}",
                            target_id,
                        )
                    )
                elif target.data_type != field.data_type:
                    report.errors.append(
                        Finding(
                            "HASSTRUCTUREDCOMPONENT_FIELD_MISMATCH",
                            f"{target_id} carries DataType {target.data_type}, but the "
                            f"field {field.name!r} of {data_type} has {field.data_type}; "
                            "Part 3 §7.22.1 requires the identical DataType",
                            target_id,
                        )
                    )
                target_rank = -1 if target.value_rank is None else target.value_rank
                field_rank = (
                    -1 if field.metadata.value_rank is None else field.metadata.value_rank
                )
                if target_rank != field_rank:
                    report.errors.append(
                        Finding(
                            "HASSTRUCTUREDCOMPONENT_FIELD_MISMATCH",
                            f"{target_id} has ValueRank {target_rank}, but the field "
                            f"{field.name!r} of {data_type} has ValueRank {field_rank}; "
                            "Part 3 §7.22.1 requires them to match",
                            target_id,
                        )
                    )

    def _is_subtype_of_data_type(
        self, child: ExpandedNodeId, parent: ExpandedNodeId
    ) -> bool | None:
        """Whether ``child`` is ``parent`` itself or a fully declared subtype of it.

        ``None`` means the walk cannot finish — a base is missing or unresolvable —
        so the caller must not claim conformance in either direction; the same
        tri-state contract as :meth:`_is_subtype_of_standard`, generalized from a
        namespace-zero number to any DataType NodeId.
        """
        if child == parent:
            return True
        seen: set[ExpandedNodeId] = set()
        pending = [child]
        unresolved = False
        while pending:
            current = pending.pop()
            if current in seen:
                continue
            seen.add(current)
            node = self._resolve(current)
            if node is None:
                unresolved = True
                continue
            for base in self._bases_of(node):
                if base == parent:
                    return True
                pending.append(base)
        return None if unresolved else False

    def _report_refinement_binding_target(
        self,
        report: ValidationReport,
        holder: UANode,
        target: UANode,
        type_label: str,
    ) -> None:
        """§5.8.5.2/§5.8.6.1: HasDataTypeRefinement binds either refinement type.

        DataTypeRefinementType (§5.8.5.2) and SubtypeRestrictionType (§5.8.6.1) are
        both bound to the DataType they refine by this edge, so the target rule
        accepts either lineage; a vendor subtype of either satisfies it too.
        """
        if target.node_class is not NodeClass.OBJECT:
            report.errors.append(
                Finding(
                    "REFINEMENT_TARGET_CLASS_MISMATCH",
                    f"{type_label} target {target.node_id} is {target.node_class.value}, "
                    "not an Object of DataTypeRefinementType or SubtypeRestrictionType",
                    holder.node_id,
                )
            )
            return
        verdicts = [
            self._instance_lineage(target, _DATA_TYPE_REFINEMENT_TYPE_ID),
            self._instance_lineage(target, _SUBTYPE_RESTRICTION_TYPE_ID),
        ]
        if True in verdicts:
            return
        if None in verdicts:
            report.indeterminate.append(
                Finding(
                    "REFINEMENT_TARGET_INDETERMINATE",
                    f"cannot determine whether {target.node_id} is a DataTypeRefinementType "
                    "or SubtypeRestrictionType subtype",
                    holder.node_id,
                )
            )
        else:
            report.errors.append(
                Finding(
                    "REFINEMENT_TARGET_CLASS_MISMATCH",
                    f"{type_label} target {target.node_id} is neither DataTypeRefinementType "
                    "nor SubtypeRestrictionType nor a subtype of either",
                    holder.node_id,
                )
            )

    def _instance_lineage(self, node: UANode, standard_number: int) -> bool | None:
        """The subtype lineage of an instance node, reached through its type definition.

        ``None`` (verdict open) also covers a missing type definition: without one the
        claimed lineage cannot be confirmed, and the caller must not claim conformance.
        """
        type_id = node.type_definition
        if type_id is None:
            return None
        return self._is_subtype_of_standard(type_id, standard_number)

    def _report_refinement_object_target(
        self,
        report: ValidationReport,
        holder: UANode,
        target: UANode,
        standard_number: int,
        expected_label: str,
        type_label: str,
    ) -> None:
        """§7.24/§7.28/§7.30: the target is an Object of the named refinement type."""
        if target.node_class is not NodeClass.OBJECT:
            report.errors.append(
                Finding(
                    "REFINEMENT_TARGET_CLASS_MISMATCH",
                    f"{type_label} target {target.node_id} is {target.node_class.value}, "
                    f"not an Object of {expected_label}",
                    holder.node_id,
                )
            )
            return
        lineage = self._instance_lineage(target, standard_number)
        if lineage is None:
            report.indeterminate.append(
                Finding(
                    "REFINEMENT_TARGET_INDETERMINATE",
                    f"cannot determine whether {target.node_id} is an {expected_label} "
                    "subtype",
                    holder.node_id,
                )
            )
        elif not lineage:
            report.errors.append(
                Finding(
                    "REFINEMENT_TARGET_CLASS_MISMATCH",
                    f"{type_label} target {target.node_id} is neither {expected_label} "
                    "nor a subtype",
                    holder.node_id,
                )
            )

    def _report_refinement_variable_target(
        self,
        report: ValidationReport,
        holder: UANode,
        target: UANode,
        type_label: str,
    ) -> None:
        """§7.25/§7.29: the target is a Variable of BaseDataVariableType or a subtype."""
        if target.node_class is not NodeClass.VARIABLE:
            report.errors.append(
                Finding(
                    "REFINEMENT_TARGET_CLASS_MISMATCH",
                    f"{type_label} target {target.node_id} is {target.node_class.value}, "
                    "not a BaseDataVariableType Variable",
                    holder.node_id,
                )
            )
            return
        lineage = self._instance_lineage(target, _BASE_DATA_VARIABLE_TYPE_ID)
        if lineage is None:
            report.indeterminate.append(
                Finding(
                    "REFINEMENT_TARGET_INDETERMINATE",
                    f"cannot determine whether {target.node_id} is a BaseDataVariableType "
                    "subtype",
                    holder.node_id,
                )
            )
        elif not lineage:
            report.errors.append(
                Finding(
                    "REFINEMENT_TARGET_CLASS_MISMATCH",
                    f"{type_label} target {target.node_id} is neither BaseDataVariableType "
                    "nor a subtype",
                    holder.node_id,
                )
            )

    def _report_refinement_type_source(
        self,
        report: ValidationReport,
        holder: UANode,
        source: UANode,
        standard_number: int,
        expected_label: str,
        type_label: str,
    ) -> None:
        """§7.25/§7.29: the source is an Object of the named refinement type.

        The pinned official corpus writes these declaration edges from the type node
        itself, so an ObjectType with the right lineage satisfies the rule as well;
        an instance source is verified through its type definition instead.
        """
        if source.node_class is NodeClass.OBJECT_TYPE:
            lineage = self._is_subtype_of_standard(source.node_id, standard_number)
        elif source.node_class is NodeClass.OBJECT:
            lineage = self._instance_lineage(source, standard_number)
        else:
            report.errors.append(
                Finding(
                    "REFINEMENT_SOURCE_CLASS_MISMATCH",
                    f"{type_label} source {source.browse_name.name} is "
                    f"{source.node_class.value}; only {expected_label} Objects may source "
                    "it",
                    holder.node_id,
                )
            )
            return
        if lineage is None:
            report.indeterminate.append(
                Finding(
                    "REFINEMENT_SOURCE_INDETERMINATE",
                    f"cannot determine whether {source.node_id} is an {expected_label} "
                    "subtype",
                    holder.node_id,
                )
            )
        elif not lineage:
            report.errors.append(
                Finding(
                    "REFINEMENT_SOURCE_CLASS_MISMATCH",
                    f"{type_label} source {source.browse_name.name} is neither "
                    f"{expected_label} nor a subtype",
                    holder.node_id,
                )
            )

    def _check_model_metadata(self, report: ValidationReport) -> None:
        """Require the NamespaceMetadataType instance for each shipped Model entry."""
        shipped_namespaces = {node.node_id.namespace for node in self._model.iter_nodes()}
        for uri in sorted(shipped_namespaces & self._model.models.keys()):
            if uri in self._external:
                continue
            candidates = metadata_objects(self._model, uri)
            if not candidates:
                report.errors.append(
                    Finding(
                        "MODEL_METADATA_MISSING",
                        f"Model {uri} has no NamespaceMetadataType instance",
                    )
                )
                continue
            if not any(
                obj.type_definition is not None
                and obj.type_definition.namespace == UA_NAMESPACE_URI
                and obj.type_definition.identifier.numeric == NAMESPACE_METADATA_TYPE_ID
                for obj in candidates
            ):
                report.errors.append(
                    Finding(
                        "MODEL_METADATA_TYPE_MISMATCH",
                        f"Model {uri} has metadata-like object(s), but none is an instance "
                        "of NamespaceMetadataType",
                        candidates[0].node_id,
                    )
                )
                continue

            typed_objects = [
                obj
                for obj in candidates
                if obj.type_definition is not None
                and obj.type_definition.namespace == UA_NAMESPACE_URI
                and obj.type_definition.identifier.numeric == NAMESPACE_METADATA_TYPE_ID
            ]
            for metadata_object in typed_objects:
                for name, type_number in _NAMESPACE_METADATA_PROPERTY_TYPES.items():
                    properties = self._metadata_property_nodes(metadata_object, name)
                    if not properties:
                        report.errors.append(
                            Finding(
                                "MODEL_METADATA_PROPERTY_MISSING",
                                f"NamespaceMetadataType instance for {uri} is missing "
                                f"mandatory Property {name}",
                                metadata_object.node_id,
                            )
                        )
                        continue
                    if len(properties) > 1:
                        report.errors.append(
                            Finding(
                                "MODEL_METADATA_PROPERTY_MULTIPLE",
                                f"NamespaceMetadataType instance for {uri} has multiple "
                                f"Properties named {name}",
                                metadata_object.node_id,
                            )
                        )
                        continue
                    property_node = properties[0]
                    if not isinstance(property_node, UAVariable):
                        report.errors.append(
                            Finding(
                                "MODEL_METADATA_PROPERTY_CLASS_MISMATCH",
                                f"NamespaceMetadata Property {name} is not a Variable",
                                property_node.node_id,
                            )
                        )
                    elif property_node.data_type != ExpandedNodeId.local(
                        NodeId.numeric_id(type_number), UA_NAMESPACE_URI
                    ):
                        report.errors.append(
                            Finding(
                                "MODEL_METADATA_PROPERTY_DATATYPE_MISMATCH",
                                f"NamespaceMetadata Property {name} must have DataType "
                                f"i={type_number}",
                                property_node.node_id,
                            )
                        )
                    elif name == "NamespaceUri" and isinstance(property_node, UAVariable):
                        self._check_metadata_namespace_uri(property_node, uri, report)

    def _check_metadata_namespace_uri(
        self, property_node: UAVariable, expected_uri: str, report: ValidationReport
    ) -> None:
        """The mandatory NamespaceUri Property must state the URI the object describes."""
        if property_node.value_xml is None:
            report.indeterminate.append(
                Finding(
                    "MODEL_METADATA_NAMESPACE_URI_INDETERMINATE",
                    "NamespaceMetadata NamespaceUri Property has no serialized Value",
                    property_node.node_id,
                )
            )
            return
        try:
            value = parse_fragment(property_node.value_xml)
        except ParseError:
            return  # VALUE_XML_INVALID reports the parse failure.
        encoded_values = [child for child in value if isinstance(child.tag, str)]
        if len(encoded_values) != 1 or local_name(encoded_values[0].tag) != "String":
            report.errors.append(
                Finding(
                    "MODEL_METADATA_NAMESPACE_URI_ENCODING_INVALID",
                    "NamespaceMetadata NamespaceUri Value must be encoded as one String",
                    property_node.node_id,
                )
            )
            return
        actual_uri = (encoded_values[0].text or "").strip()
        if actual_uri != expected_uri:
            report.errors.append(
                Finding(
                    "MODEL_METADATA_NAMESPACE_URI_MISMATCH",
                    f"NamespaceMetadata NamespaceUri {actual_uri!r} does not match "
                    f"represented namespace {expected_uri!r}",
                    property_node.node_id,
                )
            )

    def _metadata_property_nodes(self, metadata_object: UANode, name: str) -> list[UANode]:
        """Find direct metadata Properties across either serialized reference direction."""
        found: dict[ExpandedNodeId, UANode] = {}
        for node in self._model.iter_nodes():
            if node.browse_name.name != name:
                continue
            if node.parent_node_id == metadata_object.node_id or any(
                ref.type_name == "HasProperty"
                and not ref.is_forward
                and ref.target == metadata_object.node_id
                for ref in node.references
            ):
                found[node.node_id] = node
        for reference in metadata_object.references:
            if reference.type_name != "HasProperty" or not reference.is_forward:
                continue
            target = self._model.get(reference.target)
            if target is not None and target.browse_name.name == name:
                found[target.node_id] = target
        return list(found.values())

    def _check_model_versions(self, report: ValidationReport) -> None:
        """Check stated ModelVersion syntax without inferring an absent edition.

        The edition profile (``model_version_required``) decides how a *stated* version
        is judged: the pinned target profile applies the OPC 10000-6 1.05.07 text, so a
        non-SemVer ModelVersion is an error and a version beyond the frozen target core
        is visibly outside the scope; other profiles treat readable-but-padded older
        forms as edition evidence (indeterminate) and a version nobody can parse as
        broken in every edition (error).
        """
        for info in self._model.models.values():
            if info.publication_date:
                error = _scalar_lexical_error(
                    info.publication_date, "DateTime", None, None
                )
                if error is not None:
                    report.errors.append(
                        Finding(
                            "MODEL_PUBLICATION_DATE_INVALID",
                            f"Model {info.namespace_uri} PublicationDate is invalid: {error}",
                        )
                    )
            if not info.model_version:
                finding = Finding(
                    "MODEL_VERSION_MISSING",
                    f"Model {info.namespace_uri} has no ModelVersion",
                )
                if self._model_version_required is True:
                    report.errors.append(finding)
                elif self._model_version_required is None:
                    report.indeterminate.append(
                        Finding(
                            finding.code,
                            f"{finding.message}; this input does not state enough edition "
                            "metadata to decide whether it is required",
                        )
                    )
            elif not is_semantic(info.model_version):
                if normalized(info.model_version) is not None and (
                    self._model_version_required is not True
                ):
                    # Older form: the value reads as a numeric version (padded segments,
                    # fewer than three segments, leading zeros) but is not a
                    # SemanticVersionString.  Outside the pinned target profile that is
                    # edition evidence rather than a violation — the pinned corpus itself
                    # ships such forms — so it stays visibly indeterminate instead of
                    # failing compatibility input with target-edition text.
                    report.indeterminate.append(
                        Finding(
                            "MODEL_VERSION_SYNTAX",
                            f"Model {info.namespace_uri} ModelVersion {info.model_version!r} "
                            "is an older version form, not a SemanticVersionString; the "
                            "pinned OPC 10000-6 edition requires the SemanticVersionString "
                            "spelling, but this input does not select the pinned target "
                            "profile",
                        )
                    )
                else:
                    report.errors.append(
                        Finding(
                            "MODEL_VERSION_SYNTAX",
                            f"Model {info.namespace_uri} ModelVersion "
                            f"{info.model_version!r} is not a SemanticVersionString",
                        )
                    )
            elif (
                self._model_version_required is True
                and version_precedes(_FROZEN_TARGET_MODEL_VERSION, info.model_version)
            ):
                # The strict profile validates against the frozen target edition only; a
                # stated ModelVersion beyond it leaves that scope, so the profile must
                # not pass silently.  Compatibility and legacy profiles make no target
                # claim and stay silent.
                report.indeterminate.append(
                    Finding(
                        "MODEL_VERSION_BEYOND_FROZEN_TARGET",
                        f"Model {info.namespace_uri} declares ModelVersion "
                        f"{info.model_version!r}, newer than the frozen target edition "
                        f"{_FROZEN_TARGET_MODEL_VERSION} (OPC 10000-6 1.05.07); the pinned "
                        "rules do not cover a newer generation",
                    )
                )

    def _check_required_model_versions(self, report: ValidationReport) -> None:
        """Check version claims on RequiredModel entries that state a minimum release."""
        for info in self._model.models.values():
            for required in info.required_model_entries:
                if required.publication_date:
                    error = _scalar_lexical_error(
                        required.publication_date, "DateTime", None, None
                    )
                    if error is not None:
                        report.errors.append(
                            Finding(
                                "REQUIRED_MODEL_PUBLICATION_DATE_INVALID",
                                f"RequiredModel {required.namespace_uri} PublicationDate is "
                                f"invalid: {error}",
                            )
                        )
                if required.model_version and not is_semantic(required.model_version):
                    report.errors.append(
                        Finding(
                            "REQUIRED_MODEL_VERSION_SYNTAX",
                            f"RequiredModel {required.namespace_uri} ModelVersion "
                            f"{required.model_version!r} is not a SemanticVersionString",
                        )
                    )
                if required.model_version and not required.publication_date:
                    report.errors.append(
                        Finding(
                            "REQUIRED_MODEL_VERSION_METADATA_INCOMPLETE",
                            f"RequiredModel {required.namespace_uri} must specify both "
                            "ModelVersion and PublicationDate when stating a minimum version",
                        )
                    )
                elif required.publication_date and not required.model_version:
                    report.indeterminate.append(
                        Finding(
                            "REQUIRED_MODEL_VERSION_APPLICABILITY_INDETERMINATE",
                            f"RequiredModel {required.namespace_uri} states PublicationDate "
                            "without ModelVersion; the input does not establish whether this "
                            "is a minimum-version requirement",
                        )
                    )
                if (
                    not required.model_version
                    or not required.publication_date
                    or not is_semantic(required.model_version)
                    or _utc_datetime(required.publication_date) is None
                ):
                    continue
                source = self._source or self._model
                actual = source.models.get(required.namespace_uri)
                if actual is None:
                    report.indeterminate.append(
                        Finding(
                            "REQUIRED_MODEL_VERSION_COMPARISON_INDETERMINATE",
                            f"cannot compare required version for {required.namespace_uri}; "
                            "the dependency ModelTable entry is unavailable",
                        )
                    )
                    continue
                if not actual.model_version:
                    report.indeterminate.append(
                        Finding(
                            "REQUIRED_MODEL_VERSION_COMPARISON_INDETERMINATE",
                            f"loaded dependency {required.namespace_uri} has no ModelVersion "
                            "to compare with the stated minimum",
                        )
                    )
                    continue
                actual_precedes = version_precedes(
                    actual.model_version, required.model_version
                )
                if actual_precedes is None:
                    report.indeterminate.append(
                        Finding(
                            "REQUIRED_MODEL_VERSION_COMPARISON_INDETERMINATE",
                            f"cannot compare ModelVersion {actual.model_version!r} of "
                            f"{required.namespace_uri}",
                        )
                    )
                    continue
                if actual_precedes:
                    report.errors.append(
                        Finding(
                            "REQUIRED_MODEL_VERSION_UNSATISFIED",
                            f"loaded dependency {required.namespace_uri} ModelVersion "
                            f"{actual.model_version} is older than required "
                            f"{required.model_version}",
                        )
                    )
                    continue
                if version_precedes(required.model_version, actual.model_version):
                    continue  # Any later ModelVersion satisfies the minimum.
                actual_date = _utc_datetime(actual.publication_date)
                required_date = _utc_datetime(required.publication_date)
                if actual_date is None or required_date is None:
                    report.indeterminate.append(
                        Finding(
                            "REQUIRED_MODEL_VERSION_COMPARISON_INDETERMINATE",
                            f"ModelVersion matches for {required.namespace_uri}, but a "
                            "PublicationDate needed for comparison is unavailable",
                        )
                    )
                elif actual_date < required_date:
                    report.errors.append(
                        Finding(
                            "REQUIRED_MODEL_VERSION_UNSATISFIED",
                            f"loaded dependency {required.namespace_uri} has the required "
                            f"ModelVersion but an older PublicationDate",
                        )
                    )

    def _check_reference_type_declarations(self, report: ValidationReport) -> None:
        """A written reference must resolve to a reference type the importer can find.

        Types of the OPC UA namespace come with the base namespace every importer loads,
        so they need no declaration here.  A model's own reference type does: a file that
        uses ``ConnectsTo`` but drops its declaration cannot be imported on its own.
        """
        for node in self._model.iter_nodes():
            for ref in node.references:
                if (
                    node.node_class is NodeClass.REFERENCE_TYPE
                    and ref.is_forward
                    and ref.type_name not in {"HasSubtype", "HasProperty"}
                ):
                    report.errors.append(
                        Finding(
                            "REFTYPE_SOURCE_REFERENCE_FORBIDDEN",
                            f"ReferenceType {node.browse_name.name} cannot be the source of "
                            f"{ref.type_name or ref.reference_type}",
                            node.node_id,
                        )
                    )
                if ref.reference_type is None:
                    if ref.type_name:
                        report.warnings.append(
                            Finding(
                                "REFERENCE_TYPE_UNKNOWN",
                                f"reference {ref.type_name} has no resolvable type identifier",
                                node.node_id,
                            )
                        )
                    continue
                target = self._resolve(ref.reference_type)
                if target is None:
                    if (
                        ref.reference_type.namespace == UA_NAMESPACE_URI
                        and ref.reference_type.identifier.numeric
                        in _STANDARD_REFERENCE_TYPE_NUMBERS
                    ):
                        continue  # standard namespace-zero ReferenceType is predefined
                    if self._is_external(ref.reference_type):
                        continue  # the type comes with the model that is externalized
                    report.errors.append(
                        Finding(
                            "REFERENCE_TYPE_MISSING",
                            f"reference {ref.type_name or ref.reference_type} needs its type "
                            f"{ref.reference_type}, which was removed",
                            node.node_id,
                        )
                    )
                    continue
                if target.node_class is not NodeClass.REFERENCE_TYPE:
                    report.errors.append(
                        Finding(
                            "REFERENCE_TYPE_CLASS_MISMATCH",
                            f"reference type identifier {ref.reference_type} resolves to "
                            f"{target.node_class.value}, not ReferenceType",
                            node.node_id,
                        )
                    )

    def _check_type_definitions(self, report: ValidationReport) -> None:
        for node in self._model.iter_nodes():
            if node.node_class.is_type:
                # Types specialize through HasSubtype (Part 3 §5.5.2, §5.6.5, §5.8.2);
                # HasTypeDefinition connects instances to their type definition only.
                for reference in node.references:
                    if reference.type_name == "HasTypeDefinition":
                        report.errors.append(
                            Finding(
                                "TYPEDEF_ON_TYPE_NODE_FORBIDDEN",
                                f"{node.node_class.value} {node.browse_name.name} must not "
                                "use HasTypeDefinition; type nodes are specialized with "
                                "HasSubtype",
                                node.node_id,
                            )
                        )
                continue
            definition = node.type_definition
            if definition is None:
                continue
            target = self._resolve(definition)
            if target is None:
                continue  # reported by REF_TARGET_MISSING, or an external target we cannot inspect
            expected: NodeClass | None = None
            match node.node_class:
                case NodeClass.OBJECT:
                    expected = NodeClass.OBJECT_TYPE
                case NodeClass.VARIABLE:
                    expected = NodeClass.VARIABLE_TYPE
                case NodeClass.METHOD:
                    expected = NodeClass.METHOD
            if expected is not None and target.node_class is not expected:
                report.errors.append(
                    Finding(
                        "TYPEDEF_CLASS_MISMATCH",
                        f"{node.browse_name.name} declares type definition "
                        f"{target.browse_name.name} of class {target.node_class.value}, "
                        f"expected {expected.value}",
                        node.node_id,
                    )
                )
            elif (
                expected in {NodeClass.OBJECT_TYPE, NodeClass.VARIABLE_TYPE}
                and not self._is_instance_declaration(node)
            ):
                is_abstract = _boolean_attribute(target.attributes.get("IsAbstract"))
                if is_abstract:
                    report.errors.append(
                        Finding(
                            "TYPEDEF_ABSTRACT_INSTANTIATION",
                            f"{node.node_class.value} {node.browse_name.name} uses abstract "
                            f"type {target.browse_name.name} as its type definition",
                            node.node_id,
                        )
                    )

    def _check_method_attributes(self, report: ValidationReport) -> None:
        """UserExecutable may restrict, but never exceed, Executable (Part 3 §5.7.1)."""
        for node in self._model.iter_nodes():
            if node.node_class is not NodeClass.METHOD:
                continue
            executable_raw = node.attributes.get("Executable", "true")
            user_executable_raw = node.attributes.get("UserExecutable", "true")
            executable = _boolean_attribute(executable_raw)
            user_executable = _boolean_attribute(user_executable_raw)
            if executable is None or user_executable is None:
                report.errors.append(
                    Finding(
                        "METHOD_EXECUTABLE_ATTRIBUTE_INVALID",
                        "Executable and UserExecutable attributes must be Boolean values",
                        node.node_id,
                    )
                )
            elif not executable and user_executable:
                report.errors.append(
                    Finding(
                        "METHOD_USER_EXECUTABLE_EXCEEDS_EXECUTABLE",
                        "UserExecutable cannot be TRUE when Executable is FALSE",
                        node.node_id,
                    )
                )

    def _check_variable_access_levels(self, report: ValidationReport) -> None:
        """UserAccessLevel may restrict, but never exceed, AccessLevel (§5.6.2)."""
        for node in self._model.iter_nodes():
            if node.node_class is not NodeClass.VARIABLE:
                continue
            access = _unsigned_attribute(node.attributes.get("AccessLevel", "1"))
            user_access = _unsigned_attribute(node.attributes.get("UserAccessLevel", "1"))
            if access is None or user_access is None:
                report.errors.append(
                    Finding(
                        "VARIABLE_ACCESS_LEVEL_INVALID",
                        "AccessLevel and UserAccessLevel must be UInt32 values",
                        node.node_id,
                    )
                )
            elif user_access & ~access:
                report.errors.append(
                    Finding(
                        "USER_ACCESS_LEVEL_EXCEEDS_ACCESS_LEVEL",
                        "UserAccessLevel contains bits that are not enabled by AccessLevel",
                        node.node_id,
                    )
                )

    def _check_node_fields(self, report: ValidationReport) -> None:
        """Check the UANode field constraints of Part 6 F.3, Table F.2.

        SymbolicName and the localized DisplayName/Description lists carry
        edition-independent lexical and uniqueness constraints.  The pinned XSD
        applies the same ``SymbolicName`` lexeme to ``DataTypeDefinition`` and
        ``DataTypeField`` entries, so those are judged with the same rule.
        ReleaseStatus must not be specified for UAInstances that are
        InstanceDeclarations; the pinned official 1.04 corpus still ships that
        form, so outside the strict target edition the rule's applicability stays
        indeterminate instead of an error.
        """
        for node in self._model.iter_nodes():
            symbolic_candidates: list[tuple[str, str]] = []
            if node.symbolic_name is not None:
                symbolic_candidates.append(("SymbolicName", node.symbolic_name))
            definition = getattr(node, "definition", None)
            if definition is not None:
                if definition.symbolic_name is not None:
                    symbolic_candidates.append(("Definition", definition.symbolic_name))
                for group, label in (
                    (definition.fields, "Field"),
                    (definition.enum_values, "EnumValue"),
                    (definition.union_alternatives, "UnionAlternative"),
                    (definition.option_set_values, "OptionSetValue"),
                ):
                    for entry in group:
                        if entry.metadata.symbolic_name is not None:
                            symbolic_candidates.append(
                                (f"{label} {entry.name!r}", entry.metadata.symbolic_name)
                            )
            for label, symbolic in symbolic_candidates:
                if not _SYMBOLIC_NAME_PATTERN.fullmatch(symbolic):
                    report.errors.append(
                        Finding(
                            "SYMBOLIC_NAME_LEXICAL_INVALID",
                            f"{label} {symbolic!r} must start with a letter and may only "
                            "contain letters, digits and underscores",
                            node.node_id,
                        )
                    )
            for field_name, entries in (
                ("DisplayName", node.display_names),
                ("Description", node.descriptions),
            ):
                locales: dict[str, int] = {}
                for entry in entries:
                    if entry.locale is not None:
                        locales[entry.locale] = locales.get(entry.locale, 0) + 1
                for locale, count in sorted(locales.items()):
                    if count > 1:
                        report.errors.append(
                            Finding(
                                "LOCALIZED_TEXT_LOCALE_DUPLICATE",
                                f"{field_name} lists locale {locale!r} {count} times, but "
                                "there shall be only one entry per locale",
                                node.node_id,
                            )
                        )
            if (
                node.node_class in _INSTANCE_NODE_CLASSES
                and node.modelling_rule is not ModellingRule.NO_RULE
                and "ReleaseStatus" in node.attributes
            ):
                detail = (
                    f"{node.browse_name.name} is an InstanceDeclaration but specifies "
                    f"ReleaseStatus={node.attributes['ReleaseStatus']!r}"
                )
                if self._model_version_required is True:
                    report.errors.append(
                        Finding(
                            "RELEASE_STATUS_ON_INSTANCE_DECLARATION",
                            f"{detail}; the pinned OPC 10000-6 edition forbids this field "
                            "on InstanceDeclarations",
                            node.node_id,
                        )
                    )
                else:
                    # Name the edition the input actually states, when it states one:
                    # an older declared ModelVersion is evidence about the rule's
                    # applicability, a stated target-or-newer edition makes the profile
                    # choice the only reason the finding stays visible, and an
                    # undeclared edition keeps the general "cannot decide" wording.
                    info = self._model.models.get(node.node_id.namespace)
                    declared = info.model_version if info is not None else None
                    if declared and version_precedes(
                        declared, _FROZEN_TARGET_MODEL_VERSION
                    ) is True:
                        applicability = (
                            f"this input's model states ModelVersion {declared!r}, older "
                            f"than the frozen target {_FROZEN_TARGET_MODEL_VERSION}; "
                            "whether the pinned edition's prohibition reaches that "
                            "release is not part of the frozen scope"
                        )
                    elif declared:
                        applicability = (
                            f"this input's model states ModelVersion {declared!r}; the "
                            "selected profile keeps this visible without applying the "
                            "pinned target text as an error"
                        )
                    else:
                        applicability = (
                            "this input states no edition that establishes the rule applies"
                        )
                    report.indeterminate.append(
                        Finding(
                            "RELEASE_STATUS_ON_INSTANCE_DECLARATION",
                            f"{detail}; the pinned OPC 10000-6 edition forbids this field "
                            f"on InstanceDeclarations, but {applicability}",
                            node.node_id,
                        )
                    )

    def _check_datatype_references(self, report: ValidationReport) -> None:
        for node in self._model.iter_nodes():
            data_type = getattr(node, "data_type", None)
            if data_type is not None:
                target = self._resolve(data_type)
                if target is None:
                    if self._is_external(data_type):
                        continue  # the datatype comes with the externalized model
                    if (
                        data_type.namespace == UA_NAMESPACE_URI
                        and data_type.identifier.numeric in _STANDARD_DATA_TYPE_NUMBERS
                    ):
                        continue  # built-in DataTypes may be omitted from a reduced model
                    report.errors.append(
                        Finding(
                            "DATATYPE_MISSING",
                            f"datatype {data_type} is not in the model",
                            node.node_id,
                        )
                    )
                    continue
                if target.node_class is not NodeClass.DATA_TYPE:
                    report.errors.append(
                        Finding(
                            "DATATYPE_CLASS_MISMATCH",
                            f"datatype reference {data_type} resolves to a "
                            f"{target.node_class.value} node",
                            node.node_id,
                        )
                    )

            definition = getattr(node, "definition", None)
            if isinstance(node, UADataType) and definition is not None:
                known_kinds = {"Structure", "Enum", "Union", "OptionSet"}
                if definition.kind not in known_kinds:
                    report.errors.append(
                        Finding(
                            "DATATYPE_DEFINITION_KIND_UNKNOWN",
                            f"datatype {node.browse_name.name} has unknown definition kind "
                            f"{definition.kind!r}",
                            node.node_id,
                        )
                    )

                shape_mismatch = False
                if definition.kind == "Structure":
                    shape_mismatch = bool(
                        definition.enum_values
                        or definition.union_alternatives
                        or definition.option_set_values
                    )
                elif definition.kind == "Enum":
                    shape_mismatch = bool(
                        definition.fields
                        or definition.union_alternatives
                        or definition.option_set_values
                    )
                elif definition.kind == "Union":
                    shape_mismatch = bool(
                        definition.enum_values
                        or definition.option_set_values
                    )
                    field_signatures = {
                        (item.name, item.data_type) for item in definition.fields
                    }
                    alternative_signatures = {
                        (item.name, item.data_type)
                        for item in definition.union_alternatives
                    }
                    if field_signatures != alternative_signatures:
                        report.errors.append(
                            Finding(
                                "UNION_FIELD_METADATA_MISMATCH",
                                f"Union {node.browse_name.name} fields and alternatives do not "
                                "describe the same members and DataTypes",
                                node.node_id,
                            )
                        )
                elif definition.kind == "OptionSet":
                    shape_mismatch = bool(
                        definition.fields
                        or definition.enum_values
                        or definition.union_alternatives
                    )
                if shape_mismatch:
                    report.errors.append(
                        Finding(
                            "DATATYPE_DEFINITION_SHAPE_MISMATCH",
                            f"{definition.kind} datatype {node.browse_name.name} contains "
                            "members from another definition shape",
                            node.node_id,
                        )
                    )

                field_names: set[str] = set()
                for struct_field in definition.fields:
                    if not struct_field.name:
                        report.errors.append(
                            Finding(
                                "STRUCT_FIELD_NAME_EMPTY",
                                f"{node.browse_name.name} has a structure field with no name",
                                node.node_id,
                            )
                        )
                    elif struct_field.name in field_names:
                        report.errors.append(
                            Finding(
                                "STRUCT_FIELD_DUPLICATE_NAME",
                                f"{node.browse_name.name} repeats structure field "
                                f"{struct_field.name!r}",
                                node.node_id,
                            )
                        )
                    field_names.add(struct_field.name)
                    field_type = self._resolve(struct_field.data_type)
                    if field_type is not None and field_type.node_class is not NodeClass.DATA_TYPE:
                        report.errors.append(
                            Finding(
                                "STRUCT_FIELD_DATATYPE_CLASS_MISMATCH",
                                f"field {struct_field.name!r} of {node.browse_name.name} points "
                                f"to {field_type.node_class.value}, not DataType",
                                node.node_id,
                            )
                        )
                    if (
                        struct_field.data_type not in self._model.nodes
                        and not self._is_external(struct_field.data_type)
                        and not (
                            struct_field.data_type.namespace == UA_NAMESPACE_URI
                            and struct_field.data_type.identifier.numeric
                            in _STANDARD_DATA_TYPE_NUMBERS
                        )
                    ):
                        report.errors.append(
                            Finding(
                                "STRUCT_FIELD_DATATYPE_MISSING",
                                f"field {struct_field.name} of {node.browse_name.name} "
                                f"needs datatype {struct_field.data_type}",
                                node.node_id,
                            )
                        )

                enum_names: set[str] = set()
                enum_values: set[int] = set()
                for enum_value in definition.enum_values:
                    if not enum_value.name:
                        report.errors.append(
                            Finding(
                                "ENUM_NAME_EMPTY",
                                f"enum datatype {node.browse_name.name} has an empty name",
                                node.node_id,
                            )
                        )
                    elif enum_value.name in enum_names:
                        report.errors.append(
                            Finding(
                                "ENUM_DUPLICATE_NAME",
                                f"enum datatype {node.browse_name.name} repeats name "
                                f"{enum_value.name!r}",
                                node.node_id,
                            )
                        )
                    enum_names.add(enum_value.name)
                    if enum_value.value in enum_values:
                        report.errors.append(
                            Finding(
                                "ENUM_DUPLICATE_VALUE",
                                f"enum datatype {node.browse_name.name} repeats value "
                                f"{enum_value.value}",
                                node.node_id,
                            )
                        )
                    enum_values.add(enum_value.value)

                option_names: set[str] = set()
                option_values: set[int] = set()
                for option_value in definition.option_set_values:
                    if not option_value.name:
                        report.errors.append(
                            Finding(
                                "OPTIONSET_NAME_EMPTY",
                                f"OptionSet datatype {node.browse_name.name} has an empty name",
                                node.node_id,
                            )
                        )
                    elif option_value.name in option_names:
                        report.errors.append(
                            Finding(
                                "OPTIONSET_DUPLICATE_NAME",
                                f"OptionSet datatype {node.browse_name.name} repeats name "
                                f"{option_value.name!r}",
                                node.node_id,
                            )
                        )
                    option_names.add(option_value.name)
                    if option_value.value in option_values:
                        report.errors.append(
                            Finding(
                                "OPTIONSET_DUPLICATE_VALUE",
                                f"OptionSet datatype {node.browse_name.name} repeats value "
                                f"{option_value.value}",
                                node.node_id,
                            )
                        )
                    option_values.add(option_value.value)

                union_names: set[str] = set()
                for alternative in definition.union_alternatives:
                    if not alternative.name:
                        report.errors.append(
                            Finding(
                                "UNION_ALTERNATIVE_NAME_EMPTY",
                                f"union datatype {node.browse_name.name} has an empty "
                                "alternative name",
                                node.node_id,
                            )
                        )
                    elif alternative.name in union_names:
                        report.errors.append(
                            Finding(
                                "UNION_DUPLICATE_NAME",
                                f"union datatype {node.browse_name.name} repeats alternative "
                                f"{alternative.name!r}",
                                node.node_id,
                            )
                        )
                    union_names.add(alternative.name)
                    alternative_type = self._resolve(alternative.data_type)
                    if (
                        alternative_type is not None
                        and alternative_type.node_class is not NodeClass.DATA_TYPE
                    ):
                        report.errors.append(
                            Finding(
                                "UNION_ALTERNATIVE_DATATYPE_CLASS_MISMATCH",
                                f"union alternative {alternative.name!r} of "
                                f"{node.browse_name.name} points to "
                                f"{alternative_type.node_class.value}, not DataType",
                                node.node_id,
                            )
                        )
                    if (
                        alternative.data_type not in self._model.nodes
                        and not self._is_external(alternative.data_type)
                        and not (
                            alternative.data_type.namespace == UA_NAMESPACE_URI
                            and alternative.data_type.identifier.numeric
                            in _STANDARD_DATA_TYPE_NUMBERS
                        )
                    ):
                        report.errors.append(
                            Finding(
                                "UNION_ALTERNATIVE_DATATYPE_MISSING",
                                f"alternative {alternative.name} of {node.browse_name.name} "
                                f"needs datatype {alternative.data_type}",
                                node.node_id,
                        )
                    )

    def _check_data_type_definition_bases(self, report: ValidationReport) -> None:
        """Check Structure/Enum/Union/OptionSet DataTypes inherit a compatible base."""
        expected_roots = {
            "Structure": frozenset({22}),
            "Union": frozenset({22}),
            "Enum": frozenset({29}),
            "OptionSet": frozenset({3, 5, 7, 9, 22, 28, 12755}),
        }
        for node in self._model.iter_nodes():
            if not isinstance(node, UADataType) or node.definition is None:
                continue
            if (
                node.node_id.namespace == UA_NAMESPACE_URI
                and node.node_id.identifier.numeric == 29
            ):
                # The namespace-zero abstract Enumeration DataType carries an empty
                # placeholder Definition; it is the enum root, not an enum subtype.
                continue
            roots = expected_roots.get(node.definition.kind)
            if roots is None:
                continue
            derived = self._reaches_data_type_base(node, roots)
            if derived is True:
                continue
            if derived is None:
                report.indeterminate.append(
                    Finding(
                        "DATATYPE_DEFINITION_BASE_INDETERMINATE",
                        f"cannot determine whether {node.browse_name.name} inherits from its "
                        f"required {node.definition.kind} base",
                        node.node_id,
                    )
                )
            else:
                report.errors.append(
                    Finding(
                        "DATATYPE_DEFINITION_BASE_MISMATCH",
                        f"{node.definition.kind} DataType {node.browse_name.name} does not "
                        "inherit from a compatible base DataType",
                        node.node_id,
                    )
                )

    def _reaches_data_type_base(
        self, node: UADataType, allowed_roots: frozenset[int]
    ) -> bool | None:
        pending = list(self._bases_of(node))
        seen: set[ExpandedNodeId] = set()
        unresolved_external = False
        while pending:
            base_id = pending.pop()
            number = base_id.identifier.numeric
            if base_id.namespace == UA_NAMESPACE_URI and number in allowed_roots:
                return True
            if base_id in seen:
                continue
            seen.add(base_id)
            base = self._resolve(base_id)
            if base is None:
                unresolved_external = unresolved_external or self._is_external(base_id)
                continue
            if base.node_class is not NodeClass.DATA_TYPE:
                continue
            pending.extend(self._bases_of(base))
        return None if unresolved_external else False

    def _check_enum_subtypes(self, report: ValidationReport) -> None:
        """Enumeration subtypes may restrict, but not add or redefine, base values."""
        for node in self._model.iter_nodes():
            if (
                not isinstance(node, UADataType)
                or node.definition is None
                or node.definition.kind != "Enum"
            ):
                continue
            child_values = {item.value: item for item in node.definition.enum_values}
            for base_id in self._bases_of(node):
                base = self._resolve(base_id)
                if base is None:
                    if self._is_external(base_id):
                        report.indeterminate.append(
                            Finding(
                                "ENUM_SUBTYPE_INDETERMINATE",
                                f"cannot check Enumeration restrictions against external base "
                                f"{base_id}",
                                node.node_id,
                            )
                        )
                    continue
                if (
                    not isinstance(base, UADataType)
                    or base.definition is None
                    or base.definition.kind != "Enum"
                ):
                    continue
                base_values = {item.value: item for item in base.definition.enum_values}
                for value, child_item in child_values.items():
                    base_item = base_values.get(value)
                    if base_item is None:
                        report.errors.append(
                            Finding(
                                "ENUM_SUBTYPE_VALUE_ADDED",
                                f"Enumeration subtype {node.browse_name.name} adds value "
                                f"{value} not present in base {base.browse_name.name}",
                                node.node_id,
                            )
                        )
                        continue
                    if _enum_value_text(child_item) != _enum_value_text(base_item):
                        report.errors.append(
                            Finding(
                                "ENUM_SUBTYPE_TEXT_CHANGED",
                                f"Enumeration subtype {node.browse_name.name} changes the "
                                f"text for base value {value}",
                                node.node_id,
                            )
                        )

    def _check_datatype_definition_flags(self, report: ValidationReport) -> None:
        """Structure/Union definitions may only state flag combinations Table F.13 maps.

        Part 6 F.12 (Table F.12) defines the IsUnion flag and the per-field IsOptional and
        AllowSubTypes flags; Table F.13 lists the five combinations a DataTypeDefinition may
        map and states that any combination without a mapping is invalid.  Only the
        definition's own fields count: Table F.12 excludes fields inherited from a base.
        """
        for node in self._model.iter_nodes():
            if not isinstance(node, UADataType) or node.definition is None:
                continue
            definition = node.definition
            kind = definition.kind
            if kind not in {"Structure", "Union"}:
                continue
            # A union states its members as fields and as alternatives; the parser mirrors
            # both lists, and reading either shape also checks a hand-built definition.
            any_optional = any(
                field.is_optional or field.metadata.is_optional
                for field in definition.fields
            ) or any(
                alternative.is_optional or alternative.metadata.is_optional
                for alternative in definition.union_alternatives
            )
            any_subtypes = any(
                field.metadata.allow_sub_types for field in definition.fields
            ) or any(
                alternative.metadata.allow_sub_types
                for alternative in definition.union_alternatives
            )
            if any_optional and (any_subtypes or kind == "Union"):
                report.errors.append(
                    Finding(
                        "DATATYPE_DEFINITION_FLAGS_UNMAPPED",
                        f"{kind} DataType {node.browse_name.name} combines optional fields "
                        "with subtyped values or union encoding; Table F.13 has no mapping "
                        "for this combination of definition flags",
                        node.node_id,
                    )
                )

    def _check_datatype_field_flags(self, report: ValidationReport) -> None:
        """Member flags Table F.14 forbids for non-Structure members.

        IsOptional "is not specified for Enumeration, Union or OptionSet DataTypes" and
        AllowSubTypes "is omitted for Enumeration or OptionSet DataTypes" (Part 6 F.13,
        Table F.14).  Union alternatives may carry AllowSubTypes — Table F.13 maps
        UnionWithSubtypedValues — but never IsOptional.
        """
        for node in self._model.iter_nodes():
            if not isinstance(node, UADataType) or node.definition is None:
                continue
            definition = node.definition
            if definition.kind == "Enum":
                for value in definition.enum_values:
                    if value.metadata.is_optional:
                        report.errors.append(
                            Finding(
                                "DATATYPE_FIELD_OPTIONAL_FORBIDDEN",
                                f"enum datatype {node.browse_name.name} marks value "
                                f"{value.name!r} IsOptional; the flag is not specified "
                                "for Enumeration DataTypes",
                                node.node_id,
                            )
                        )
                    if value.metadata.allow_sub_types:
                        report.errors.append(
                            Finding(
                                "DATATYPE_FIELD_ALLOW_SUBTYPES_FORBIDDEN",
                                f"enum datatype {node.browse_name.name} marks value "
                                f"{value.name!r} AllowSubTypes; the flag is omitted "
                                "for Enumeration DataTypes",
                                node.node_id,
                            )
                        )
            elif definition.kind == "OptionSet":
                for option_value in definition.option_set_values:
                    if option_value.metadata.is_optional:
                        report.errors.append(
                            Finding(
                                "DATATYPE_FIELD_OPTIONAL_FORBIDDEN",
                                f"OptionSet datatype {node.browse_name.name} marks value "
                                f"{option_value.name!r} IsOptional; the flag is not "
                                "specified for OptionSet DataTypes",
                                node.node_id,
                            )
                        )
                    if option_value.metadata.allow_sub_types:
                        report.errors.append(
                            Finding(
                                "DATATYPE_FIELD_ALLOW_SUBTYPES_FORBIDDEN",
                                f"OptionSet datatype {node.browse_name.name} marks value "
                                f"{option_value.name!r} AllowSubTypes; the flag is omitted "
                                "for OptionSet DataTypes",
                                node.node_id,
                            )
                        )
            elif definition.kind == "Union":
                for alternative in definition.union_alternatives:
                    if alternative.is_optional or alternative.metadata.is_optional:
                        report.errors.append(
                            Finding(
                                "DATATYPE_FIELD_OPTIONAL_FORBIDDEN",
                                f"union datatype {node.browse_name.name} marks alternative "
                                f"{alternative.name!r} IsOptional; the flag is not "
                                "specified for Union DataTypes",
                                node.node_id,
                            )
                        )

    def _check_optionset_subtypes(self, report: ValidationReport) -> None:
        """OptionSet subtypes repeat every bit of their supertype (Part 3 §8.40).

        A subtype may refine the semantics of a bit and may add bits of its own, but each
        entry of the supertype's OptionSetValues must be repeated or refined, so a bit the
        supertype defines may not go missing.  The semantic half of "repeated or refined"
        is not checkable from the document, and the length-stability rule needs the
        OptionSetLength Property, which the model does not carry.
        """
        for node in self._model.iter_nodes():
            if (
                not isinstance(node, UADataType)
                or node.definition is None
                or node.definition.kind != "OptionSet"
            ):
                continue
            child_bits = {item.value for item in node.definition.option_set_values}
            for base_id in self._bases_of(node):
                base = self._resolve(base_id)
                if base is None:
                    if self._is_external(base_id):
                        report.indeterminate.append(
                            Finding(
                                "OPTIONSET_SUBTYPE_INDETERMINATE",
                                f"cannot check OptionSet bit inclusion against external "
                                f"base {base_id}",
                                node.node_id,
                            )
                        )
                    continue
                if (
                    not isinstance(base, UADataType)
                    or base.definition is None
                    or base.definition.kind != "OptionSet"
                ):
                    continue
                for value in base.definition.option_set_values:
                    if value.value not in child_bits:
                        report.errors.append(
                            Finding(
                                "OPTIONSET_SUBTYPE_VALUE_MISSING",
                                f"OptionSet subtype {node.browse_name.name} does not repeat "
                                f"or refine bit {value.value} of base "
                                f"{base.browse_name.name}",
                                node.node_id,
                            )
                        )

    def _check_value_datatypes(self, report: ValidationReport) -> None:
        """Check supported scalar, array, and Matrix wire encodings.

        Simple DataTypes inherit their built-in encoding and Enumerations use Int32.
        Supported scalar Structure ExtensionObjects are checked against local field
        definitions; Union/OptionSet, binary ExtensionObjects, optional-field masks, and
        other unimplemented encodings remain explicitly indeterminate.
        """
        for node in self._model.iter_nodes():
            if node.node_class is not NodeClass.VARIABLE or node.value_xml is None:
                continue
            data_type = getattr(node, "data_type", None)
            if data_type is None:
                report.indeterminate.append(
                    Finding(
                        "VALUE_CHECK_INDETERMINATE",
                        "Value/DataType consistency is not checked for a missing DataType",
                        node.node_id,
                    )
                )
                continue
            scalar = self._scalar_value_type(data_type)
            data_type_node = self._resolve(data_type)
            builtin_complex_tag = None
            if data_type.namespace == UA_NAMESPACE_URI:
                builtin_complex_tag = {
                    23: "DataValue",
                    25: "DiagnosticInfo",
                }.get(data_type.identifier.numeric)
            structured_type = (
                data_type_node
                if isinstance(data_type_node, UADataType)
                and data_type_node.definition is not None
                and data_type_node.definition.kind in {"Structure", "Union", "OptionSet"}
                and scalar is None
                else None
            )
            value_rank = getattr(node, "value_rank", None)
            supported_rank = value_rank in {None, -3, -2, -1, 0, 1} or (
                isinstance(value_rank, int) and 1 < value_rank <= 2_147_483_647
            )
            if not supported_rank or (
                scalar is None and structured_type is None and builtin_complex_tag is None
            ):
                if data_type_node is None and builtin_complex_tag is None:
                    message = (
                        "Value/DataType consistency is not checked because DataType "
                        f"{data_type} is not available in this model"
                    )
                else:
                    message = (
                        "Value/DataType consistency is not checked for this structured, "
                        "abstract, or non-scalar DataType"
                    )
                report.indeterminate.append(
                    Finding(
                        "VALUE_CHECK_INDETERMINATE",
                        message,
                        node.node_id,
                    )
                )
                continue
            if structured_type is not None and value_rank not in {None, -1, 1}:
                report.indeterminate.append(
                    Finding(
                        "VALUE_CHECK_INDETERMINATE",
                        "structured Values are checked only as scalar or one-dimensional "
                        "ExtensionObjects",
                        node.node_id,
                    )
                )
                continue
            if builtin_complex_tag is not None and value_rank not in {None, -1, 1}:
                report.indeterminate.append(
                    Finding(
                        "VALUE_CHECK_INDETERMINATE",
                        f"{builtin_complex_tag} arrays are checked only as scalar or "
                        "one-dimensional values",
                        node.node_id,
                    )
                )
                continue
            try:
                value = parse_fragment(node.value_xml)
            except ParseError as exc:
                report.errors.append(
                    Finding(
                        "VALUE_XML_INVALID",
                        f"serialized Value cannot be parsed: {exc}",
                        node.node_id,
                    )
                )
                continue
            children = [child for child in value if isinstance(child.tag, str)]
            if len(children) != 1:
                report.indeterminate.append(
                    Finding(
                        "VALUE_CHECK_INDETERMINATE",
                        "Value does not contain exactly one directly encoded scalar",
                        node.node_id,
                    )
                )
                continue
            if structured_type is not None:
                value_element = children[0]
                if value_rank == 1:
                    if local_name(value_element.tag) != "ListOfExtensionObject":
                        report.errors.append(
                            Finding(
                                "VALUE_DATATYPE_MISMATCH",
                                "array of structured Values requires ListOfExtensionObject",
                                node.node_id,
                            )
                        )
                        continue
                    for extension_object in value_element:
                        if local_name(extension_object.tag) != "ExtensionObject":
                            report.errors.append(
                                Finding(
                                    "VALUE_DATATYPE_MISMATCH",
                                    "structured array item is not an ExtensionObject",
                                    node.node_id,
                                )
                            )
                            break
                        self._check_extension_object(
                            node, structured_type, extension_object, report
                        )
                elif local_name(value_element.tag) == "ExtensionObject":
                    self._check_extension_object(node, structured_type, value_element, report)
                else:
                    report.errors.append(
                        Finding(
                            "VALUE_DATATYPE_MISMATCH",
                            f"structured Value is encoded as {local_name(value_element.tag)}, "
                            "not ExtensionObject",
                            node.node_id,
                        )
                    )
                continue
            if builtin_complex_tag is not None:
                value_element = children[0]
                if value_rank == 1:
                    expected_list_tag = f"ListOf{builtin_complex_tag}"
                    if local_name(value_element.tag) != expected_list_tag:
                        report.errors.append(
                            Finding(
                                "VALUE_DATATYPE_MISMATCH",
                                f"array of {builtin_complex_tag} requires {expected_list_tag}",
                                node.node_id,
                            )
                        )
                        continue
                    for item in value_element:
                        if local_name(item.tag) != builtin_complex_tag:
                            report.errors.append(
                                Finding(
                                    "VALUE_DATATYPE_MISMATCH",
                                    f"{expected_list_tag} contains {local_name(item.tag)}",
                                    node.node_id,
                                )
                            )
                            break
                        self._check_builtin_complex_value(
                            node, builtin_complex_tag, item, report
                        )
                elif local_name(value_element.tag) == builtin_complex_tag:
                    self._check_builtin_complex_value(
                        node, builtin_complex_tag, value_element, report
                    )
                else:
                    report.errors.append(
                        Finding(
                            "VALUE_DATATYPE_MISMATCH",
                            f"Value is encoded as {local_name(value_element.tag)}, but "
                            f"DataType requires {builtin_complex_tag}",
                            node.node_id,
                        )
                    )
                continue
            if scalar is None:
                continue
            expected_tag, minimum, maximum = scalar
            child = children[0]
            actual_tag = local_name(child.tag)
            if actual_tag == "Matrix":
                if value_rank not in {0, -2} and not (
                    value_rank is not None and value_rank > 1
                ):
                    report.errors.append(
                        Finding(
                            "VALUE_DATATYPE_MISMATCH",
                            f"ValueRank {value_rank if value_rank is not None else -1} does "
                            "not permit a multidimensional Matrix Value",
                            node.node_id,
                        )
                    )
                else:
                    required_rank = (
                        value_rank
                        if value_rank is not None and value_rank > 1
                        else None
                    )
                    self._check_matrix_value(
                        node,
                        data_type,
                        child,
                        required_rank,
                        expected_tag,
                        minimum,
                        maximum,
                        report,
                    )
                continue
            if value_rank is not None and value_rank > 1:
                report.errors.append(
                    Finding(
                        "VALUE_DATATYPE_MISMATCH",
                        f"ValueRank {value_rank} requires a Matrix Value, found {actual_tag}",
                        node.node_id,
                    )
                )
                continue
            expected_list_tag = f"ListOf{expected_tag}"
            if value_rank in {0, 1} and actual_tag != expected_list_tag:
                report.errors.append(
                    Finding(
                        "VALUE_DATATYPE_MISMATCH",
                        f"Value is encoded as {actual_tag}, but DataType and ValueRank "
                        f"require {expected_list_tag}",
                        node.node_id,
                    )
                )
                continue
            if actual_tag == expected_list_tag:
                if value_rank in {None, -1}:
                    report.errors.append(
                        Finding(
                            "VALUE_DATATYPE_MISMATCH",
                            f"ValueRank {value_rank if value_rank is not None else -1} is scalar, "
                            "but Value is encoded as an array",
                            node.node_id,
                        )
                    )
                    continue
                dimensions = tuple(getattr(node, "array_dimensions", ()))
                unknown_shape = len(dimensions) > 1
                items = [item for item in child if isinstance(item.tag, str)]
                if dimensions and not unknown_shape:
                    try:
                        maximum_length = int(dimensions[0])
                    except ValueError:
                        maximum_length = 0
                    if maximum_length > 0 and len(items) > maximum_length:
                        report.errors.append(
                            Finding(
                                "VALUE_ARRAY_DIMENSION_EXCEEDED",
                                f"Value contains {len(items)} elements, exceeding the declared "
                                f"maximum ArrayDimensions {maximum_length}",
                                node.node_id,
                            )
                        )
                        continue
                invalid_items = False
                for item in items:
                    item_tag = local_name(item.tag)
                    if item_tag != expected_tag:
                        report.errors.append(
                            Finding(
                                "VALUE_DATATYPE_MISMATCH",
                                f"array item is encoded as {item_tag}, but DataType requires "
                                f"{expected_tag}",
                                node.node_id,
                            )
                        )
                        invalid_items = True
                        break
                    error = _encoded_scalar_error(item, expected_tag, minimum, maximum)
                    if error is not None:
                        report.errors.append(
                            Finding(
                                "VALUE_LEXICAL_INVALID",
                                f"array item is not valid for {expected_tag}: {error}",
                                node.node_id,
                            )
                        )
                        invalid_items = True
                        break
                    self._check_enumeration_value(node, data_type, item.text or "", report)
                if invalid_items:
                    continue
                if unknown_shape:
                    report.indeterminate.append(
                        Finding(
                            "VALUE_CHECK_INDETERMINATE",
                            "array element encodings are checked, but multidimensional Value "
                            "shape is not interpreted",
                            node.node_id,
                        )
                    )
                continue
            if actual_tag != expected_tag:
                report.errors.append(
                    Finding(
                        "VALUE_DATATYPE_MISMATCH",
                        f"Value is encoded as {actual_tag}, but DataType requires "
                        f"{expected_tag}",
                        node.node_id,
                    )
                )
                continue
            error = _encoded_scalar_error(child, expected_tag, minimum, maximum)
            if error is not None:
                report.errors.append(
                    Finding(
                        "VALUE_LEXICAL_INVALID",
                        f"Value is not valid for {expected_tag}: {error}",
                        node.node_id,
                    )
                )
            else:
                self._check_enumeration_value(node, data_type, child.text or "", report)

    def _check_matrix_value(
        self,
        node: UANode,
        data_type: ExpandedNodeId,
        matrix: Any,
        value_rank: int | None,
        expected_tag: str,
        minimum: int | None,
        maximum: int | None,
        report: ValidationReport,
    ) -> None:
        """Check Matrix dimensions and flattened primitive items for a multidimensional Value."""
        dimensions_element = next(
            (item for item in matrix if local_name(item.tag) == "Dimensions"), None
        )
        elements_element = next(
            (item for item in matrix if local_name(item.tag) == "Elements"), None
        )
        if dimensions_element is None or elements_element is None:
            report.indeterminate.append(
                Finding(
                    "VALUE_CHECK_INDETERMINATE",
                    "Matrix Value has no Dimensions or Elements to verify its shape",
                    node.node_id,
                )
            )
            return
        dimensions: list[int] = []
        invalid_dimensions = False
        for item in dimensions_element:
            if not isinstance(item.tag, str):
                continue
            lexical = (item.text or "").strip()
            try:
                dimension = int(lexical)
            except ValueError:
                dimension = -1
            if local_name(item.tag) != "Int32" or dimension <= 0 or dimension > 2_147_483_647:
                report.errors.append(
                    Finding(
                        "VALUE_MATRIX_DIMENSION_INVALID",
                        f"Matrix Dimension {lexical!r} is not a positive Int32",
                        node.node_id,
                    )
                )
                invalid_dimensions = True
                break
            dimensions.append(dimension)
        if invalid_dimensions:
            return
        if (
            (value_rank is not None and len(dimensions) != value_rank)
            or (value_rank is None and len(dimensions) < 2)
        ):
            expected_dimensions = str(value_rank) if value_rank is not None else "at least two"
            report.errors.append(
                Finding(
                    "VALUE_MATRIX_RANK_MISMATCH",
                    f"ValueRank {value_rank if value_rank is not None else '0/Any'} requires "
                    f"{expected_dimensions} Matrix dimensions, "
                    f"found {len(dimensions)}",
                    node.node_id,
                )
            )
            return

        declared_dimensions = tuple(getattr(node, "array_dimensions", ()))
        if declared_dimensions:
            for index, (actual, declared) in enumerate(
                zip(dimensions, declared_dimensions, strict=False)
            ):
                try:
                    declared_maximum = int(declared)
                except ValueError:
                    continue  # The general ArrayDimensions check already diagnosed this.
                if declared_maximum > 0 and actual > declared_maximum:
                    report.errors.append(
                        Finding(
                            "VALUE_ARRAY_DIMENSION_EXCEEDED",
                            f"Matrix dimension {index} is {actual}, exceeding declared maximum "
                            f"{declared_maximum}",
                            node.node_id,
                        )
                    )
                    return

        elements = [item for item in elements_element if isinstance(item.tag, str)]
        expected_count = math.prod(dimensions)
        if len(elements) != expected_count:
            report.errors.append(
                Finding(
                    "VALUE_MATRIX_ELEMENT_COUNT_MISMATCH",
                    f"Matrix dimensions {tuple(dimensions)} require {expected_count} values, "
                    f"found {len(elements)}",
                    node.node_id,
                )
            )
            return
        for item in elements:
            item_tag = local_name(item.tag)
            if item_tag != expected_tag:
                report.errors.append(
                    Finding(
                        "VALUE_DATATYPE_MISMATCH",
                        f"Matrix item is encoded as {item_tag}, but DataType requires "
                        f"{expected_tag}",
                        node.node_id,
                    )
                )
                return
            error = _encoded_scalar_error(item, expected_tag, minimum, maximum)
            if error is not None:
                report.errors.append(
                    Finding(
                        "VALUE_LEXICAL_INVALID",
                        f"Matrix item is not valid for {expected_tag}: {error}",
                        node.node_id,
                    )
                )
                return
            self._check_enumeration_value(node, data_type, item.text or "", report)

    def _check_extension_object(
        self,
        variable: UANode,
        data_type: UADataType,
        extension_object: Any,
        report: ValidationReport,
    ) -> None:
        """Check a locally described XML ExtensionObject's encoding and Structure body."""
        type_id_element = next(
            (item for item in extension_object.iter() if local_name(item.tag) == "TypeId"),
            None,
        )
        identifier_element = (
            next(
                (item for item in type_id_element.iter() if local_name(item.tag) == "Identifier"),
                None,
            )
            if type_id_element is not None
            else None
        )
        raw_type_id = (
            (identifier_element.text or "").strip()
            if identifier_element is not None
            else ""
        )
        type_id = dict(variable.value_identifiers).get(raw_type_id)
        if type_id is None:
            report.indeterminate.append(
                Finding(
                    "VALUE_EXTENSIONOBJECT_TYPEID_INDETERMINATE",
                    "ExtensionObject TypeId has no resolved encoding NodeId",
                    variable.node_id,
                )
            )
            return

        encoding_ids = {data_type.node_id}
        candidate_models = [self._model]
        if self._source is not None and self._source is not self._model:
            candidate_models.append(self._source)
        for candidate_model in candidate_models:
            for owner in candidate_model.iter_nodes():
                for reference in owner.references:
                    if reference.type_name != "HasEncoding":
                        continue
                    if owner.node_id == data_type.node_id and reference.is_forward:
                        encoding_ids.add(reference.target)
                    elif reference.target == data_type.node_id and not reference.is_forward:
                        encoding_ids.add(owner.node_id)
        if type_id not in encoding_ids:
            if len(encoding_ids) == 1:
                report.indeterminate.append(
                    Finding(
                        "VALUE_EXTENSIONOBJECT_TYPEID_INDETERMINATE",
                        f"DataType {data_type.node_id} declares no HasEncoding relation for "
                        f"ExtensionObject TypeId {type_id}",
                        variable.node_id,
                    )
                )
            elif self._is_external(type_id) and self._resolve(type_id) is None:
                report.indeterminate.append(
                    Finding(
                        "VALUE_EXTENSIONOBJECT_TYPEID_INDETERMINATE",
                        f"ExtensionObject encoding {type_id} is external and unavailable",
                        variable.node_id,
                    )
                )
            else:
                report.errors.append(
                    Finding(
                        "VALUE_EXTENSIONOBJECT_TYPEID_MISMATCH",
                        f"ExtensionObject TypeId {type_id} is not an encoding of "
                        f"DataType {data_type.node_id}",
                        variable.node_id,
                    )
                )
            return

        body = next(
            (item for item in extension_object if local_name(item.tag) == "Body"), None
        )
        body_elements = (
            [item for item in body if isinstance(item.tag, str)] if body is not None else []
        )
        if len(body_elements) != 1:
            report.indeterminate.append(
                Finding(
                    "VALUE_STRUCTURE_ENCODING_INDETERMINATE",
                    "ExtensionObject Body is absent or does not contain one XML structure",
                    variable.node_id,
                )
            )
            return
        body_value = body_elements[0]
        if local_name(body_value.tag) == "ByteString":
            report.indeterminate.append(
                Finding(
                    "VALUE_STRUCTURE_ENCODING_INDETERMINATE",
                    "binary ExtensionObject bodies are not decoded by the semantic validator",
                    variable.node_id,
                )
            )
            return
        definition = data_type.definition
        assert definition is not None  # The caller only invokes this for Structure definitions.
        expected_name = definition.name or data_type.browse_name.name
        if local_name(body_value.tag) != expected_name:
            report.errors.append(
                Finding(
                    "VALUE_STRUCTURE_TYPE_MISMATCH",
                    f"ExtensionObject Body element {local_name(body_value.tag)!r} does not "
                    f"match DataType {expected_name!r}",
                    variable.node_id,
                )
            )
            return
        if definition.kind == "Union":
            self._check_union_fields(variable, data_type, body_value, report)
        else:
            self._check_structure_fields(variable, data_type, body_value, report)

    def _check_union_fields(
        self,
        variable: UANode,
        data_type: UADataType,
        body: Any,
        report: ValidationReport,
    ) -> None:
        """Check the switch field and active alternative of a Union XML encoding."""
        definition = data_type.definition
        assert definition is not None and definition.kind == "Union"
        elements = [child for child in body if isinstance(child.tag, str)]
        switches = [child for child in elements if local_name(child.tag) == "SwitchField"]
        if len(switches) > 1:
            report.errors.append(
                Finding(
                    "VALUE_UNION_SWITCH_INVALID",
                    "Union body contains multiple SwitchField elements",
                    variable.node_id,
                )
            )
            return
        if switches:
            switch_text = (switches[0].text or "").strip()
            try:
                switch = int(switch_text, 10)
            except ValueError:
                switch = -1
            if switch < 0 or switch > 4_294_967_295:
                report.errors.append(
                    Finding(
                        "VALUE_UNION_SWITCH_INVALID",
                        f"Union SwitchField {switch_text!r} is not a UInt32",
                        variable.node_id,
                    )
                )
                return
        else:
            switch = 0  # Part 6 defines a missing or zero SwitchField as the NULL value.

        alternatives = [
            child for child in elements if local_name(child.tag) != "SwitchField"
        ]
        if switch == 0:
            if alternatives:
                report.errors.append(
                    Finding(
                        "VALUE_UNION_SWITCH_INVALID",
                        "NULL Union has an encoded alternative",
                        variable.node_id,
                    )
                )
            return
        if switch > len(definition.union_alternatives):
            report.errors.append(
                Finding(
                    "VALUE_UNION_SWITCH_INVALID",
                    f"Union SwitchField {switch} exceeds the {len(definition.union_alternatives)} "
                    "defined alternatives",
                    variable.node_id,
                )
            )
            return
        selected = definition.union_alternatives[switch - 1]
        if len(alternatives) != 1 or local_name(alternatives[0].tag) != selected.name:
            report.errors.append(
                Finding(
                    "VALUE_UNION_FIELD_MISMATCH",
                    f"Union SwitchField {switch} selects {selected.name!r}, but the body "
                    "does not contain exactly that alternative",
                    variable.node_id,
                )
            )
            return
        rank = selected.metadata.value_rank
        scalar = self._scalar_value_type(selected.data_type)
        if rank in {None, -1} and scalar is not None:
            expected_tag, minimum, maximum = scalar
            field_element = alternatives[0]
            error = _encoded_scalar_error(field_element, expected_tag, minimum, maximum)
            if error is not None:
                report.errors.append(
                    Finding(
                        "VALUE_LEXICAL_INVALID",
                        f"Union field {selected.name!r} is not valid for {expected_tag}: {error}",
                        variable.node_id,
                    )
                )
            else:
                self._check_enumeration_value(
                    variable,
                    selected.data_type,
                    field_element.text or "",
                    report,
                )
            return
        nested_type = self._resolve(selected.data_type)
        if (
            rank in {None, -1}
            and isinstance(nested_type, UADataType)
            and nested_type.definition is not None
            and nested_type.definition.kind == "Structure"
        ):
            self._check_structure_fields(variable, nested_type, alternatives[0], report)
            return
        report.indeterminate.append(
            Finding(
                "VALUE_UNION_FIELD_INDETERMINATE",
                f"Union field {selected.name!r} uses an unsupported DataType or shape",
                variable.node_id,
            )
        )

    def _check_structure_fields(
        self,
        variable: UANode,
        data_type: UADataType,
        body: Any,
        report: ValidationReport,
        *,
        depth: int = 0,
    ) -> None:
        """Check the directly representable scalar fields of a Structure XML body."""
        if depth >= 16:
            report.indeterminate.append(
                Finding(
                    "VALUE_STRUCTURE_ENCODING_INDETERMINATE",
                    "nested Structure Value exceeds the validator's depth bound",
                    variable.node_id,
                )
            )
            return
        fields = self._structure_fields(data_type, set())
        if fields is None:
            report.indeterminate.append(
                Finding(
                    "VALUE_STRUCTURE_ENCODING_INDETERMINATE",
                    f"base Structure fields of {data_type.browse_name.name} are unavailable",
                    variable.node_id,
                )
            )
            return
        optional_fields = [
            field for field in fields if field.is_optional or field.metadata.is_optional
        ]

        field_elements: dict[str, list[Any]] = {}
        mask_elements: list[Any] = []
        for element in body:
            if isinstance(element.tag, str):
                name = local_name(element.tag)
                if name == "EncodingMask":
                    mask_elements.append(element)
                else:
                    field_elements.setdefault(name, []).append(element)
        if optional_fields:
            if len(mask_elements) != 1:
                report.errors.append(
                    Finding(
                        "VALUE_STRUCTURE_ENCODING_MASK_INVALID",
                        "Structure with optional fields requires exactly one EncodingMask",
                        variable.node_id,
                    )
                )
                return
            mask_text = (mask_elements[0].text or "").strip()
            try:
                encoding_mask = int(mask_text, 10)
            except ValueError:
                encoding_mask = -1
            if encoding_mask < 0 or encoding_mask > 2**64 - 1:
                report.errors.append(
                    Finding(
                        "VALUE_STRUCTURE_ENCODING_MASK_INVALID",
                        f"EncodingMask {mask_text!r} is not a UInt64",
                        variable.node_id,
                    )
                )
                return
            if encoding_mask >> len(optional_fields):
                report.errors.append(
                    Finding(
                        "VALUE_STRUCTURE_ENCODING_MASK_INVALID",
                        "EncodingMask sets bits that do not identify optional fields",
                        variable.node_id,
                    )
                )
                return
            for index, optional_field in enumerate(optional_fields):
                mask_includes_field = bool(encoding_mask & (1 << index))
                field_is_present = bool(field_elements.get(optional_field.name))
                if mask_includes_field != field_is_present:
                    report.errors.append(
                        Finding(
                            "VALUE_STRUCTURE_ENCODING_MASK_MISMATCH",
                            f"EncodingMask bit {index} and field {optional_field.name!r} "
                            "presence do not agree",
                            variable.node_id,
                        )
                    )
        elif mask_elements:
            report.errors.append(
                Finding(
                    "VALUE_STRUCTURE_ENCODING_MASK_INVALID",
                    "EncodingMask is only valid for a Structure with optional fields",
                    variable.node_id,
                )
            )
        expected_names = {field.name for field in fields}
        for name in sorted(set(field_elements) - expected_names):
            report.errors.append(
                Finding(
                    "VALUE_STRUCTURE_FIELD_UNKNOWN",
                    f"Structure {data_type.browse_name.name} contains unknown field {name!r}",
                    variable.node_id,
                )
            )
        for struct_field in fields:
            elements = field_elements.get(struct_field.name, [])
            if len(elements) > 1:
                report.errors.append(
                    Finding(
                        "VALUE_STRUCTURE_FIELD_MULTIPLE",
                        f"Structure {data_type.browse_name.name} repeats field "
                        f"{struct_field.name!r}",
                        variable.node_id,
                    )
                )
                continue
            if not elements:
                # Part 6 XML structure encoding permits omitted fields; a decoder uses
                # the field DataType's default value.
                continue
            element = elements[0]
            field_rank = struct_field.metadata.value_rank
            scalar = self._scalar_value_type(struct_field.data_type)
            if field_rank == 1 and scalar is not None:
                expected_tag, minimum, maximum = scalar
                items = [item for item in element if isinstance(item.tag, str)]
                dimensions = struct_field.metadata.array_dimensions
                if dimensions:
                    try:
                        maximum_length = int(dimensions[0])
                    except ValueError:
                        maximum_length = 0
                    if maximum_length > 0 and len(items) > maximum_length:
                        report.errors.append(
                            Finding(
                                "VALUE_ARRAY_DIMENSION_EXCEEDED",
                                f"Structure field {struct_field.name!r} contains {len(items)} "
                                f"elements, exceeding its ArrayDimensions maximum {maximum_length}",
                                variable.node_id,
                            )
                        )
                        continue
                for item in items:
                    if local_name(item.tag) != expected_tag:
                        report.errors.append(
                            Finding(
                                "VALUE_DATATYPE_MISMATCH",
                                f"Structure field {struct_field.name!r} item is encoded as "
                                f"{local_name(item.tag)}, expected {expected_tag}",
                                variable.node_id,
                            )
                        )
                        break
                    error = _encoded_scalar_error(item, expected_tag, minimum, maximum)
                    if error is not None:
                        report.errors.append(
                            Finding(
                                "VALUE_LEXICAL_INVALID",
                                f"Structure field {struct_field.name!r} item is not valid for "
                                f"{expected_tag}: {error}",
                                variable.node_id,
                            )
                        )
                        break
                    self._check_enumeration_value(
                        variable,
                        struct_field.data_type,
                        item.text or "",
                        report,
                    )
                continue
            if field_rank in {None, -1} and scalar is not None:
                expected_tag, minimum, maximum = scalar
                error = _encoded_scalar_error(element, expected_tag, minimum, maximum)
                if error is not None:
                    report.errors.append(
                        Finding(
                            "VALUE_LEXICAL_INVALID",
                            f"Structure field {struct_field.name!r} is not valid for "
                            f"{expected_tag}: {error}",
                            variable.node_id,
                        )
                    )
                else:
                    self._check_enumeration_value(
                        variable,
                        struct_field.data_type,
                        element.text or "",
                        report,
                    )
                continue
            nested_type = self._resolve(struct_field.data_type)
            if (
                field_rank in {None, -1}
                and isinstance(nested_type, UADataType)
                and nested_type.definition is not None
                and nested_type.definition.kind == "Structure"
            ):
                self._check_structure_fields(
                    variable, nested_type, element, report, depth=depth + 1
                )
            else:
                report.indeterminate.append(
                    Finding(
                        "VALUE_STRUCTURE_FIELD_INDETERMINATE",
                        f"field {struct_field.name!r} uses an unsupported or unavailable "
                        "DataType/shape",
                        variable.node_id,
                    )
                )
        if data_type.definition is not None and data_type.definition.kind == "OptionSet":
            value_elements = field_elements.get("Value", [])
            valid_bits_elements = field_elements.get("ValidBits", [])
            if len(value_elements) > 1 or len(valid_bits_elements) > 1:
                # Repeats are already diagnosed by the field loop above —
                # VALUE_STRUCTURE_FIELD_MULTIPLE for declared (inherited)
                # Value/ValidBits fields, VALUE_STRUCTURE_FIELD_UNKNOWN for an
                # undeclared body shape — so returning keeps exactly one
                # diagnostic per problem instead of decoding an arbitrary first
                # element into a spurious second one.
                return
            value_text = (
                (value_elements[0].text or "").strip() if value_elements else ""
            )
            valid_bits_text = (
                (valid_bits_elements[0].text or "").strip()
                if valid_bits_elements
                else ""
            )
            try:
                value_bytes = base64.b64decode("".join(value_text.split()), validate=True)
                valid_bits_bytes = base64.b64decode(
                    "".join(valid_bits_text.split()), validate=True
                )
            except ValueError:
                # Undecodable base64 in a declared Value/ValidBits field was
                # reported as VALUE_LEXICAL_INVALID by the field loop above (the
                # same strict base64 check); an undeclared body shape already
                # failed VALUE_STRUCTURE_FIELD_UNKNOWN.
                return
            if len(value_bytes) != len(valid_bits_bytes):
                report.errors.append(
                    Finding(
                        "VALUE_OPTIONSET_VALIDBITS_LENGTH_MISMATCH",
                        f"OptionSet Value has {len(value_bytes)} bytes but ValidBits has "
                        f"{len(valid_bits_bytes)} bytes",
                        variable.node_id,
                    )
                )
            if value_bytes and valid_bits_bytes:
                # Length and lexical form are checked above; which declared
                # OptionSet values the bits select is not decoded.  Say so
                # instead of passing silently (todo.md line 107).
                report.indeterminate.append(
                    Finding(
                        "VALUE_OPTIONSET_SEMANTICS_INDETERMINATE",
                        "OptionSet bit semantics (which declared OptionSet values the "
                        "Value/ValidBits bits select) are not decoded by the semantic "
                        "validator",
                        variable.node_id,
                    )
                )

    def _structure_fields(
        self, data_type: UADataType, seen: set[ExpandedNodeId]
    ) -> list[StructureField] | None:
        """Collect inherited Structure fields from base to subtype, cycle-safely."""
        if data_type.node_id in seen or len(seen) >= 16:
            return None
        seen.add(data_type.node_id)
        fields: list[StructureField] = []
        for base_id in self._bases_of(data_type):
            base = self._resolve(base_id)
            if not isinstance(base, UADataType):
                if base_id.namespace in self._external:
                    return None
                continue
            if base.definition is not None and base.definition.kind == "Structure":
                inherited = self._structure_fields(base, seen)
                if inherited is None:
                    return None
                fields.extend(inherited)
        if data_type.definition is not None:
            fields.extend(data_type.definition.fields)
        return fields

    def _check_builtin_complex_value(
        self,
        variable: UANode,
        type_name: str,
        element: Any,
        report: ValidationReport,
        *,
        depth: int = 0,
    ) -> None:
        """Check supported DataValue and DiagnosticInfo fields with a recursion bound."""
        if depth >= 10:
            report.indeterminate.append(
                Finding(
                    "VALUE_CHECK_INDETERMINATE",
                    f"nested {type_name} exceeds the validator's recursion bound",
                    variable.node_id,
                )
            )
            return
        if type_name == "DataValue":
            self._check_data_value_fields(variable, element, report, depth=depth)
        elif type_name == "DiagnosticInfo":
            self._check_diagnostic_info_fields(variable, element, report, depth=depth)

    def _check_data_value_fields(
        self, variable: UANode, element: Any, report: ValidationReport, *, depth: int
    ) -> None:
        allowed = {
            "Value",
            "StatusCode",
            "SourceTimestamp",
            "SourcePicoseconds",
            "ServerTimestamp",
            "ServerPicoseconds",
        }
        fields: dict[str, list[Any]] = {}
        for child in element:
            if isinstance(child.tag, str):
                fields.setdefault(local_name(child.tag), []).append(child)
        self._report_unknown_complex_fields(variable, fields, allowed, "DataValue", report)
        for name, items in fields.items():
            if len(items) > 1:
                report.errors.append(
                    Finding(
                        "VALUE_COMPLEX_FIELD_MULTIPLE",
                        f"DataValue repeats field {name!r}",
                        variable.node_id,
                    )
                )
        for name in ("SourceTimestamp", "ServerTimestamp"):
            for item in fields.get(name, ()):
                error = _scalar_lexical_error(
                    (item.text or "").strip(), "DateTime", None, None
                )
                if error is not None:
                    report.errors.append(
                        Finding("VALUE_LEXICAL_INVALID", f"{name}: {error}", variable.node_id)
                    )
        for name in ("SourcePicoseconds", "ServerPicoseconds"):
            for item in fields.get(name, ()):
                error = _scalar_lexical_error(
                    (item.text or "").strip(), "UInt16", 0, 2**16 - 1
                )
                if error is not None:
                    report.errors.append(
                        Finding("VALUE_LEXICAL_INVALID", f"{name}: {error}", variable.node_id)
                    )
        for item in fields.get("StatusCode", ()):
            error = _encoded_scalar_error(item, "StatusCode", None, None)
            if error is not None:
                report.errors.append(
                    Finding("VALUE_LEXICAL_INVALID", f"StatusCode: {error}", variable.node_id)
                )
        for item in fields.get("Value", ()):
            variant_value = next(
                (child for child in item if local_name(child.tag) == "Value"), None
            )
            if variant_value is None:
                if any(isinstance(child.tag, str) for child in item):
                    report.errors.append(
                        Finding(
                            "VALUE_DATATYPE_MISMATCH",
                            "DataValue.Value Variant is missing its Value wrapper",
                            variable.node_id,
                        )
                    )
                continue  # Null Variant.
            payloads = [child for child in variant_value if isinstance(child.tag, str)]
            if len(payloads) != 1:
                report.indeterminate.append(
                    Finding(
                        "VALUE_CHECK_INDETERMINATE",
                        "DataValue contains a Variant with no single encoded payload",
                        variable.node_id,
                    )
                )
                continue
            self._check_variant_payload(variable, payloads[0], report, depth=depth + 1)

    def _check_variant_payload(
        self, variable: UANode, payload: Any, report: ValidationReport, *, depth: int
    ) -> None:
        tag = local_name(payload.tag)
        if tag == "Matrix":
            children = [child for child in payload if local_name(child.tag) == "Elements"]
            dimensions_element = next(
                (child for child in payload if local_name(child.tag) == "Dimensions"), None
            )
            if dimensions_element is None or len(children) != 1:
                report.indeterminate.append(
                    Finding(
                        "VALUE_CHECK_INDETERMINATE",
                        "DataValue Matrix lacks Dimensions or Elements",
                        variable.node_id,
                    )
                )
                return
            dimensions: list[int] = []
            for item in dimensions_element:
                try:
                    dimension = int((item.text or "").strip())
                except ValueError:
                    dimension = -1
                if local_name(item.tag) != "Int32" or dimension <= 0:
                    report.errors.append(
                        Finding(
                            "VALUE_MATRIX_DIMENSION_INVALID",
                            "DataValue Matrix dimensions must be positive Int32 values",
                            variable.node_id,
                        )
                    )
                    return
                dimensions.append(dimension)
            encoded = [item for item in children[0] if isinstance(item.tag, str)]
            if len(dimensions) < 2 or math.prod(dimensions) != len(encoded):
                report.errors.append(
                    Finding(
                        "VALUE_MATRIX_ELEMENT_COUNT_MISMATCH",
                        "DataValue Matrix dimensions do not match its Elements count",
                        variable.node_id,
                    )
                )
                return
            element_tag = local_name(encoded[0].tag) if encoded else ""
            descriptor = next(
                (item for item in _SCALAR_VALUE_TYPES.values() if item[0] == element_tag),
                None,
            )
            if descriptor is None:
                report.indeterminate.append(
                    Finding(
                        "VALUE_CHECK_INDETERMINATE",
                        f"DataValue Matrix item type {element_tag!r} is unsupported",
                        variable.node_id,
                    )
                )
                return
            for item in encoded:
                item_tag = local_name(item.tag)
                if item_tag != element_tag:
                    report.errors.append(
                        Finding(
                            "VALUE_DATATYPE_MISMATCH",
                            f"DataValue Matrix item {item_tag} does not match {element_tag}",
                            variable.node_id,
                        )
                    )
                    return
                error = _encoded_scalar_error(item, *descriptor)
                if error is not None:
                    report.errors.append(
                        Finding(
                            "VALUE_LEXICAL_INVALID",
                            f"DataValue Matrix item is invalid for {element_tag}: {error}",
                            variable.node_id,
                        )
                    )
                    return
            return

        if tag == "ExtensionObject":
            report.indeterminate.append(
                Finding(
                    "VALUE_CHECK_INDETERMINATE",
                    "ExtensionObject inside a DataValue Variant needs its declared DataType",
                    variable.node_id,
                )
            )
            return
        if tag.startswith("ListOf"):
            element_tag = tag.removeprefix("ListOf")
            descriptor = next(
                (item for item in _SCALAR_VALUE_TYPES.values() if item[0] == element_tag),
                None,
            )
            if descriptor is None:
                report.indeterminate.append(
                    Finding(
                        "VALUE_CHECK_INDETERMINATE",
                        f"DataValue Variant array type {element_tag!r} is unsupported",
                        variable.node_id,
                    )
                )
                return
            for item in payload:
                if not isinstance(item.tag, str):
                    continue
                if local_name(item.tag) != element_tag:
                    report.errors.append(
                        Finding(
                            "VALUE_DATATYPE_MISMATCH",
                            f"DataValue array item {local_name(item.tag)} does not match "
                            f"{element_tag}",
                            variable.node_id,
                        )
                    )
                    return
                error = _encoded_scalar_error(item, *descriptor)
                if error is not None:
                    report.errors.append(
                        Finding(
                            "VALUE_LEXICAL_INVALID",
                            f"DataValue array item is not valid for {element_tag}: {error}",
                            variable.node_id,
                        )
                    )
                    return
            return
        if tag == "DataValue":
            self._check_builtin_complex_value(
                variable, "DataValue", payload, report, depth=depth
            )
            return
        if tag == "DiagnosticInfo":
            self._check_builtin_complex_value(
                variable, "DiagnosticInfo", payload, report, depth=depth
            )
            return
        descriptor = next(
            (item for item in _SCALAR_VALUE_TYPES.values() if item[0] == tag), None
        )
        if descriptor is None:
            report.indeterminate.append(
                Finding(
                    "VALUE_CHECK_INDETERMINATE",
                    f"DataValue Variant payload type {tag!r} is unsupported",
                    variable.node_id,
                )
            )
            return
        error = _encoded_scalar_error(payload, *descriptor)
        if error is not None:
            report.errors.append(
                Finding(
                    "VALUE_LEXICAL_INVALID",
                    f"DataValue Variant {tag}: {error}",
                    variable.node_id,
                )
            )

    def _check_diagnostic_info_fields(
        self, variable: UANode, element: Any, report: ValidationReport, *, depth: int
    ) -> None:
        allowed = {
            "SymbolicId",
            "NamespaceUri",
            "Locale",
            "LocalizedText",
            "AdditionalInfo",
            "InnerStatusCode",
            "InnerDiagnosticInfo",
        }
        fields: dict[str, list[Any]] = {}
        for child in element:
            if isinstance(child.tag, str):
                fields.setdefault(local_name(child.tag), []).append(child)
        self._report_unknown_complex_fields(variable, fields, allowed, "DiagnosticInfo", report)
        for name, items in fields.items():
            if len(items) > 1:
                report.errors.append(
                    Finding(
                        "VALUE_COMPLEX_FIELD_MULTIPLE",
                        f"DiagnosticInfo repeats field {name!r}",
                        variable.node_id,
                    )
                )
        for name in ("SymbolicId", "NamespaceUri", "Locale", "LocalizedText"):
            for item in fields.get(name, ()):
                error = _scalar_lexical_error(
                    (item.text or "").strip(), "Int32", -(2**31), 2**31 - 1
                )
                if error is not None:
                    report.errors.append(
                        Finding("VALUE_LEXICAL_INVALID", f"{name}: {error}", variable.node_id)
                    )
        for item in fields.get("InnerStatusCode", ()):
            error = _encoded_scalar_error(item, "StatusCode", None, None)
            if error is not None:
                report.errors.append(
                    Finding("VALUE_LEXICAL_INVALID", f"InnerStatusCode: {error}", variable.node_id)
                )
        for item in fields.get("InnerDiagnosticInfo", ()):
            self._check_builtin_complex_value(
                variable, "DiagnosticInfo", item, report, depth=depth + 1
            )

    def _report_unknown_complex_fields(
        self,
        variable: UANode,
        fields: dict[str, list[Any]],
        allowed: set[str],
        type_name: str,
        report: ValidationReport,
    ) -> None:
        for name in sorted(set(fields) - allowed):
            report.errors.append(
                Finding(
                    "VALUE_COMPLEX_FIELD_UNKNOWN",
                    f"{type_name} contains unknown field {name!r}",
                    variable.node_id,
                )
            )

    def _scalar_value_type(
        self,
        data_type: ExpandedNodeId,
        seen: set[ExpandedNodeId] | None = None,
    ) -> tuple[str, int | None, int | None] | None:
        """Resolve directly supported wire encodings, including Simple and Enum types.

        Part 3 §5.8.2 states that Simple DataTypes use their built-in supertype's
        encoding and Enumeration DataTypes are encoded as Int32. Integer-backed
        OptionSets use their unsigned integer supertype.
        """
        if data_type.namespace == UA_NAMESPACE_URI:
            number = data_type.identifier.numeric
            direct = _SCALAR_VALUE_TYPES.get(number) if number is not None else None
            if direct is not None:
                return direct
            if number == 256:  # IdType is a namespace-zero Enumeration DataType.
                return _ENUMERATION_VALUE_TYPE

        visited = set() if seen is None else seen
        if data_type in visited:
            return None
        visited.add(data_type)
        node = self._resolve(data_type)
        if not isinstance(node, UADataType):
            return None
        definition = node.definition
        if definition is not None:
            if definition.kind == "Enum":
                return _ENUMERATION_VALUE_TYPE
            if definition.kind in {"Structure", "Union"}:
                return None
            if definition.kind == "OptionSet":
                for base in self._bases_of(node):
                    scalar = self._scalar_value_type(base, visited)
                    if scalar is not None and scalar[0] in {
                        "Byte",
                        "UInt16",
                        "UInt32",
                        "UInt64",
                    }:
                        return scalar
                return None
        for base in self._bases_of(node):
            scalar = self._scalar_value_type(base, visited)
            if scalar is not None:
                return scalar
        return None

    def _enumeration_info(
        self,
        data_type: ExpandedNodeId,
        seen: set[ExpandedNodeId] | None = None,
    ) -> tuple[bool, frozenset[int] | None]:
        """Return whether a DataType is an Enumeration and its locally declared values."""
        if data_type.namespace == UA_NAMESPACE_URI:
            number = data_type.identifier.numeric
            if number in _STANDARD_ENUMERATION_VALUES:
                return True, _STANDARD_ENUMERATION_VALUES[number]
            if number == 29:  # Abstract Enumeration supertype.
                return True, None
        visited = set() if seen is None else seen
        if data_type in visited:
            return False, None
        visited.add(data_type)
        node = self._resolve(data_type)
        if not isinstance(node, UADataType):
            return False, None
        definition = node.definition
        if definition is not None:
            if definition.kind == "Enum":
                return True, frozenset(item.value for item in definition.enum_values)
            if definition.kind in {"Structure", "Union", "OptionSet"}:
                return False, None
        for base in self._bases_of(node):
            is_enum, values = self._enumeration_info(base, visited)
            if is_enum:
                return True, values
        return False, None

    def _check_enumeration_value(
        self,
        node: UANode,
        data_type: ExpandedNodeId,
        lexical: str,
        report: ValidationReport,
    ) -> None:
        is_enumeration, values = self._enumeration_info(data_type)
        if not is_enumeration:
            return
        if values is None:
            report.indeterminate.append(
                Finding(
                    "VALUE_ENUMERATION_MEMBERSHIP_INDETERMINATE",
                    f"cannot check whether {lexical!r} is declared for Enumeration {data_type}",
                    node.node_id,
                )
            )
            return
        try:
            number = int(lexical, 10)
        except ValueError:
            return  # The scalar lexical checker reports the malformed integer.
        if number not in values:
            report.errors.append(
                Finding(
                    "VALUE_ENUMERATION_VALUE_INVALID",
                    f"Enumeration value {number} is not declared by DataType {data_type}",
                    node.node_id,
                )
            )

    def _check_value_rank_dimensions(self, report: ValidationReport) -> None:
        """Check ValueRank and ArrayDimensions against Part 3 §5.6.2 declarations."""
        for node in self._model.iter_nodes():
            if node.node_class not in {NodeClass.VARIABLE, NodeClass.VARIABLE_TYPE}:
                continue
            rank = getattr(node, "value_rank", None)
            # The pinned NodeSet schema defaults an omitted ValueRank to Scalar (-1).
            rank = -1 if rank is None else rank
            dimensions = tuple(getattr(node, "array_dimensions", ()))
            if rank < -3 or rank > 2_147_483_647:
                report.errors.append(
                    Finding(
                        "VALUE_RANK_INVALID",
                        f"ValueRank {rank} is outside the Int32 domain starting at -3",
                        node.node_id,
                    )
                )
                continue
            if rank == -1 and dimensions:
                report.errors.append(
                    Finding(
                        "ARRAY_DIMENSIONS_SCALAR",
                        "ArrayDimensions must be absent for a scalar ValueRank",
                        node.node_id,
                    )
                )
                continue
            if rank > 0 and dimensions and len(dimensions) != rank:
                report.errors.append(
                    Finding(
                        "ARRAY_DIMENSIONS_RANK_MISMATCH",
                        f"ValueRank {rank} requires {rank} ArrayDimensions entries, "
                        f"found {len(dimensions)}",
                        node.node_id,
                    )
                )
                continue
            for dimension in dimensions:
                try:
                    value = int(dimension)
                except ValueError:
                    value = -1
                if value < 0 or value > 4_294_967_295:
                    report.errors.append(
                        Finding(
                            "ARRAY_DIMENSION_INVALID",
                            f"ArrayDimensions entry {dimension!r} is not an UInt32",
                            node.node_id,
                        )
                    )
                    break

    def _check_method_argument_values(self, report: ValidationReport) -> None:
        """Validate the static Argument records stored on method argument properties."""
        for node in self._model.iter_nodes():
            if (
                node.node_class is not NodeClass.VARIABLE
                or node.browse_name.name not in {"InputArguments", "OutputArguments"}
                or node.value_xml is None
            ):
                continue
            try:
                value = parse_fragment(node.value_xml)
            except ParseError as exc:
                report.errors.append(
                    Finding("METHOD_ARGUMENT_VALUE_INVALID", str(exc), node.node_id)
                )
                continue
            arguments = [item for item in value.iter() if local_name(item.tag) == "Argument"]
            extension_objects = [
                item for item in value.iter() if local_name(item.tag) == "ExtensionObject"
            ]
            if extension_objects and not arguments:
                report.indeterminate.append(
                    Finding(
                        "METHOD_ARGUMENTS_INDETERMINATE",
                        f"{node.browse_name.name} contains an unsupported ExtensionObject shape",
                        node.node_id,
                    )
                )
                continue
            names: set[str] = set()
            identifiers = dict(node.value_identifiers)
            for argument in arguments:
                fields = {
                    local_name(child.tag): child
                    for child in argument
                }
                name_element = fields.get("Name")
                name = (name_element.text or "").strip() if name_element is not None else ""
                if not name:
                    report.errors.append(
                        Finding(
                            "METHOD_ARGUMENT_NAME_EMPTY",
                            f"{node.browse_name.name} contains an Argument with no Name",
                            node.node_id,
                        )
                    )
                elif name in names:
                    report.errors.append(
                        Finding(
                            "METHOD_ARGUMENT_NAME_DUPLICATE",
                            f"{node.browse_name.name} repeats Argument name {name!r}",
                            node.node_id,
                        )
                    )
                names.add(name)

                data_type = fields.get("DataType")
                identifier_element = (
                    next(
                        (
                            item
                            for item in data_type.iter()
                            if local_name(item.tag) == "Identifier"
                        ),
                        None,
                    )
                    if data_type is not None
                    else None
                )
                raw_identifier = (
                    (identifier_element.text or "").strip()
                    if identifier_element is not None
                    else ""
                )
                argument_type = identifiers.get(raw_identifier)
                if argument_type is None:
                    if data_type is None or identifier_element is None or not raw_identifier:
                        report.errors.append(
                            Finding(
                                "METHOD_ARGUMENT_DATATYPE_MISSING",
                                f"Argument {name or '<unnamed>'} has no DataType NodeId",
                                node.node_id,
                            )
                        )
                    else:
                        report.indeterminate.append(
                            Finding(
                                "METHOD_ARGUMENT_DATATYPE_INDETERMINATE",
                                f"Argument {name or '<unnamed>'} has no resolved "
                                "DataType identifier",
                                node.node_id,
                            )
                        )
                    continue
                target = self._resolve(argument_type)
                if target is None:
                    if self._is_external(argument_type):
                        report.indeterminate.append(
                            Finding(
                                "METHOD_ARGUMENT_DATATYPE_INDETERMINATE",
                                f"Argument {name or '<unnamed>'} DataType {argument_type} "
                                "is external",
                                node.node_id,
                            )
                        )
                    elif not (
                        argument_type.namespace == UA_NAMESPACE_URI
                        and argument_type.identifier.numeric in _STANDARD_DATA_TYPE_NUMBERS
                    ):
                        report.errors.append(
                            Finding(
                                "METHOD_ARGUMENT_DATATYPE_MISSING",
                                f"Argument {name or '<unnamed>'} needs DataType {argument_type}",
                                node.node_id,
                            )
                        )
                elif target.node_class is not NodeClass.DATA_TYPE:
                    report.errors.append(
                        Finding(
                            "METHOD_ARGUMENT_DATATYPE_CLASS_MISMATCH",
                            f"Argument {name or '<unnamed>'} DataType resolves to "
                            f"{target.node_class.value}, not DataType",
                            node.node_id,
                        )
                    )

    def _check_method_declarations(self, report: ValidationReport) -> None:
        """Check declaration targets and compare locally available method signatures."""
        for method in self._model.iter_nodes():
            declaration_id = method.method_declaration_id
            if method.node_class is not NodeClass.METHOD or declaration_id is None:
                continue
            declaration = self._resolve(declaration_id)
            if declaration is None:
                if self._is_external(declaration_id):
                    report.indeterminate.append(
                        Finding(
                            "METHOD_DECLARATION_INDETERMINATE",
                            f"method declaration {declaration_id} is external and unavailable",
                            method.node_id,
                        )
                    )
                continue  # a missing local target is reported by _check_reference_targets
            if declaration.node_class is not NodeClass.METHOD:
                report.errors.append(
                    Finding(
                        "METHOD_DECLARATION_CLASS_MISMATCH",
                        f"MethodDeclarationId {declaration_id} resolves to "
                        f"{declaration.node_class.value}, not Method",
                        method.node_id,
                    )
                )
                continue

            for direction in ("InputArguments", "OutputArguments"):
                actual = self._method_argument_signature(method, direction, report)
                declared = self._method_argument_signature(declaration, direction, report)
                if actual is None or declared is None:
                    continue
                if actual != declared:
                    report.errors.append(
                        Finding(
                            "METHOD_SIGNATURE_MISMATCH",
                            f"{direction} on {method.browse_name.name} does not match its "
                            f"method declaration {declaration.browse_name.name}",
                            method.node_id,
                        )
                    )

    def _method_argument_signature(
        self, method: UANode, direction: str, report: ValidationReport
    ) -> tuple[tuple[str, ExpandedNodeId, int, tuple[int, ...]], ...] | None:
        """Return a normalized method signature, or None when its evidence is unsupported."""
        cache_key = (method.node_id, direction)
        if cache_key in self._method_signature_cache:
            return self._method_signature_cache[cache_key]

        def remember(
            result: tuple[tuple[str, ExpandedNodeId, int, tuple[int, ...]], ...] | None,
        ) -> tuple[tuple[str, ExpandedNodeId, int, tuple[int, ...]], ...] | None:
            self._method_signature_cache[cache_key] = result
            return result

        property_model = (
            self._model
            if method.node_id in self._model.nodes
            else self._source or self._model
        )
        properties = [
            node
            for node in property_model.iter_nodes()
            if node.node_class is NodeClass.VARIABLE
            and node.browse_name.name == direction
            and (
                node.parent_node_id == method.node_id
                or any(
                    ref.type_name == "HasProperty"
                    and not ref.is_forward
                    and ref.target == method.node_id
                    for ref in node.references
                )
            )
        ]
        if not properties:
            return remember(())
        if len(properties) > 1:
            report.errors.append(
                Finding(
                    "METHOD_ARGUMENT_PROPERTY_MULTIPLE",
                    f"{method.browse_name.name} has multiple {direction} properties",
                    method.node_id,
                )
            )
            return remember(None)

        argument_property = properties[0]
        if argument_property.value_xml is None:
            report.indeterminate.append(
                Finding(
                    "METHOD_SIGNATURE_INDETERMINATE",
                    f"{direction} has no serialized Value to compare",
                    argument_property.node_id,
                )
            )
            return remember(None)
        try:
            value = parse_fragment(argument_property.value_xml)
        except ParseError as exc:
            report.errors.append(
                Finding("METHOD_ARGUMENT_VALUE_INVALID", str(exc), argument_property.node_id)
            )
            return remember(None)

        argument_elements = [item for item in value.iter() if local_name(item.tag) == "Argument"]
        extension_objects = [
            item for item in value.iter() if local_name(item.tag) == "ExtensionObject"
        ]
        if extension_objects and not argument_elements:
            report.indeterminate.append(
                Finding(
                    "METHOD_SIGNATURE_INDETERMINATE",
                    f"{direction} uses an unsupported Argument encoding",
                    argument_property.node_id,
                )
            )
            return remember(None)

        identifiers = dict(argument_property.value_identifiers)
        signature: list[tuple[str, ExpandedNodeId, int, tuple[int, ...]]] = []
        complete = True
        for argument in argument_elements:
            fields = {local_name(child.tag): child for child in argument}
            name_element = fields.get("Name")
            name = (name_element.text or "").strip() if name_element is not None else ""
            data_type = fields.get("DataType")
            identifier_element = (
                next(
                    (item for item in data_type.iter() if local_name(item.tag) == "Identifier"),
                    None,
                )
                if data_type is not None
                else None
            )
            raw_identifier = (
                (identifier_element.text or "").strip()
                if identifier_element is not None
                else ""
            )
            resolved_type = identifiers.get(raw_identifier)
            rank_element = fields.get("ValueRank")
            rank_text = (
                (rank_element.text or "").strip() if rank_element is not None else "0"
            )
            dimensions_element = fields.get("ArrayDimensions")
            dimensions_text = (
                [
                    (item.text or "").strip()
                    for item in dimensions_element.iter()
                    if item is not dimensions_element and (item.text or "").strip()
                ]
                if dimensions_element is not None
                else []
            )

            if not name or resolved_type is None:
                report.indeterminate.append(
                    Finding(
                        "METHOD_SIGNATURE_INDETERMINATE",
                        f"{direction} contains an incomplete Argument record",
                        argument_property.node_id,
                    )
                )
                complete = False
                continue
            try:
                rank = int(rank_text)
                dimensions = tuple(int(item) for item in dimensions_text)
            except ValueError:
                report.errors.append(
                    Finding(
                        "METHOD_ARGUMENT_RANK_INVALID",
                        f"{direction} contains an invalid ValueRank or ArrayDimensions",
                        argument_property.node_id,
                    )
                )
                complete = False
                continue
            if rank < -3 or rank > 2_147_483_647:
                report.errors.append(
                    Finding(
                        "METHOD_ARGUMENT_RANK_INVALID",
                        f"{direction} Argument ValueRank {rank} is outside the Int32 domain",
                        argument_property.node_id,
                    )
                )
                complete = False
                continue
            if (rank > 0 and len(dimensions) != rank) or (rank <= 0 and dimensions):
                report.errors.append(
                    Finding(
                        "METHOD_ARGUMENT_ARRAY_SHAPE_INVALID",
                        f"{direction} Argument ValueRank {rank} is inconsistent with "
                        f"ArrayDimensions {dimensions}",
                        argument_property.node_id,
                    )
                )
                complete = False
                continue
            if any(dimension < 0 or dimension > 4_294_967_295 for dimension in dimensions):
                report.errors.append(
                    Finding(
                        "METHOD_ARGUMENT_ARRAY_DIMENSION_INVALID",
                        f"{direction} Argument ArrayDimensions entries must be UInt32",
                        argument_property.node_id,
                    )
                )
                complete = False
                continue
            signature.append((name, resolved_type, rank, dimensions))

        return remember(tuple(signature) if complete else None)

    def _check_method_argument_descriptions(self, report: ValidationReport) -> None:
        """Check Part 3 Method argument-description references against Argument records."""
        description_edges: dict[ExpandedNodeId, set[tuple[ExpandedNodeId, str]]] = {}
        for owner in self._model.iter_nodes():
            for reference in owner.references:
                if reference.type_name not in {
                    "HasArgumentDescription",
                    "HasOptionalInputArgumentDescription",
                }:
                    continue
                source_id, target_id = (
                    (owner.node_id, reference.target)
                    if reference.is_forward
                    else (reference.target, owner.node_id)
                )
                source = self._resolve(source_id)
                if source is None:
                    if self._is_external(source_id):
                        report.indeterminate.append(
                            Finding(
                                "METHOD_ARGUMENT_DESCRIPTION_INDETERMINATE",
                                f"HasArgumentDescription source {source_id} is external",
                                owner.node_id,
                            )
                        )
                    else:
                        report.errors.append(
                            Finding(
                                "METHOD_ARGUMENT_DESCRIPTION_SOURCE_MISSING",
                                f"HasArgumentDescription source {source_id} is missing",
                                owner.node_id,
                            )
                        )
                    continue
                if source.node_class is not NodeClass.METHOD:
                    report.errors.append(
                        Finding(
                            "METHOD_ARGUMENT_DESCRIPTION_SOURCE_CLASS_MISMATCH",
                            f"HasArgumentDescription source {source_id} is "
                            f"{source.node_class.value}, not Method",
                            source_id,
                        )
                    )
                    continue

                target = self._resolve(target_id)
                if target is None:
                    if self._is_external(target_id):
                        report.indeterminate.append(
                            Finding(
                                "METHOD_ARGUMENT_DESCRIPTION_INDETERMINATE",
                                f"argument description target {target_id} is external",
                                source_id,
                            )
                        )
                    else:
                        report.errors.append(
                            Finding(
                                "METHOD_ARGUMENT_DESCRIPTION_TARGET_MISSING",
                                f"argument description target {target_id} is missing",
                                source_id,
                            )
                        )
                    continue
                if target.node_class is not NodeClass.VARIABLE:
                    report.errors.append(
                        Finding(
                            "METHOD_ARGUMENT_DESCRIPTION_CLASS_MISMATCH",
                            f"HasArgumentDescription target {target_id} is "
                            f"{target.node_class.value}, not Variable",
                            source_id,
                        )
                    )
                    continue
                description_edges.setdefault(source_id, set()).add(
                    (target_id, reference.type_name)
                )

        for method in self._model.iter_nodes():
            if method.node_class is not NodeClass.METHOD:
                continue

            arguments: dict[str, list[ExpandedNodeId]] = {}
            argument_directions: dict[str, set[str]] = {}
            unknown_directions: set[str] = set()
            for direction in ("InputArguments", "OutputArguments"):
                signature = self._method_argument_signature(method, direction, report)
                if signature is None:
                    unknown_directions.add(direction)
                    continue
                for name, data_type, _rank, _dimensions in signature:
                    arguments.setdefault(name, []).append(data_type)
                    argument_directions.setdefault(name, set()).add(direction)
            for name, data_types in arguments.items():
                if len(data_types) > 1 and len(argument_directions[name]) > 1:
                    report.errors.append(
                        Finding(
                            "METHOD_ARGUMENT_NAME_DUPLICATE",
                            f"argument name {name!r} is repeated across {method.browse_name.name}",
                            method.node_id,
                        )
                    )

            described: dict[str, list[tuple[UANode, str]]] = {}
            for target_id, reference_type in description_edges.get(method.node_id, set()):
                target = self._resolve(target_id)
                if target is not None:
                    described.setdefault(target.browse_name.name, []).append(
                        (target, reference_type)
                    )

            for name, targets in described.items():
                if self._method_is_instance_declaration(method):
                    for target, _reference_type in targets:
                        if target.modelling_rule is not ModellingRule.MANDATORY:
                            report.errors.append(
                                Finding(
                                    "METHOD_ARGUMENT_DESCRIPTION_MODELLING_RULE",
                                    "argument-description Variables on a Method "
                                    "InstanceDeclaration must use the Mandatory ModellingRule",
                                    target.node_id,
                                )
                            )
                optional_input_reference = any(
                    reference_type == "HasOptionalInputArgumentDescription"
                    for _target, reference_type in targets
                )
                if optional_input_reference and "InputArguments" in unknown_directions:
                    report.indeterminate.append(
                        Finding(
                            "METHOD_OPTIONAL_INPUT_DESCRIPTION_INDETERMINATE",
                            f"cannot determine whether description {name!r} names an input "
                            "Argument because InputArguments are unsupported or incomplete",
                            method.node_id,
                        )
                    )
                elif (
                    optional_input_reference
                    and "InputArguments" not in argument_directions.get(name, set())
                    and name in arguments
                ):
                    report.errors.append(
                        Finding(
                            "METHOD_OPTIONAL_INPUT_DESCRIPTION_NOT_INPUT",
                            f"HasOptionalInputArgumentDescription target {name!r} does not "
                            "describe an InputArguments entry",
                            method.node_id,
                        )
                    )
                if name not in arguments:
                    if unknown_directions:
                        report.indeterminate.append(
                            Finding(
                                "METHOD_ARGUMENT_DESCRIPTION_INDETERMINATE",
                                f"cannot determine whether description Variable {name!r} "
                                "matches an Argument because its signature is incomplete",
                                method.node_id,
                            )
                        )
                    else:
                        report.errors.append(
                            Finding(
                                "METHOD_ARGUMENT_DESCRIPTION_NAME_MISMATCH",
                                f"description Variable BrowseName {name!r} does not match "
                                "an Argument",
                                method.node_id,
                            )
                        )
                    continue
                if len(targets) > 1:
                    report.errors.append(
                        Finding(
                            "METHOD_ARGUMENT_DESCRIPTION_MULTIPLE",
                            f"argument {name!r} has multiple description Variables",
                            method.node_id,
                        )
                    )
                expected_types = arguments[name]
                target = targets[0][0]
                actual_type = target.data_type if isinstance(target, UAVariable) else None
                if actual_type is None:
                    report.indeterminate.append(
                        Finding(
                            "METHOD_ARGUMENT_DESCRIPTION_DATATYPE_INDETERMINATE",
                            f"description Variable for argument {name!r} has no DataType",
                            target.node_id,
                        )
                    )
                elif any(data_type != actual_type for data_type in expected_types):
                    report.errors.append(
                        Finding(
                            "METHOD_ARGUMENT_DESCRIPTION_DATATYPE_MISMATCH",
                            f"description Variable for argument {name!r} has DataType "
                            f"{actual_type}, expected {expected_types}",
                            target.node_id,
                        )
                    )

    def _method_is_instance_declaration(self, method: UANode) -> bool:
        """Whether the Method is declared by an ObjectType rather than an Object."""
        return self._is_instance_declaration(method)

    def _is_instance_declaration(self, node: UANode) -> bool:
        """Whether a node is anywhere beneath a type declaration, including nested children."""
        if not self._hierarchical_parents_loaded:
            parents: dict[ExpandedNodeId, set[ExpandedNodeId]] = {}
            for child in self._model.iter_nodes():
                if child.parent_node_id is not None:
                    parents.setdefault(child.node_id, set()).add(child.parent_node_id)
                for reference in child.references:
                    if self._is_hierarchical_reference(reference) is not True:
                        continue
                    parent_id, child_id = (
                        (child.node_id, reference.target)
                        if reference.is_forward
                        else (reference.target, child.node_id)
                    )
                    parents.setdefault(child_id, set()).add(parent_id)
            self._hierarchical_parents = parents
            self._hierarchical_parents_loaded = True

        pending = list(self._hierarchical_parents.get(node.node_id, ()))
        seen: set[ExpandedNodeId] = set()
        while pending:
            parent_id = pending.pop()
            if parent_id in seen:
                continue
            seen.add(parent_id)
            parent = self._resolve(parent_id)
            if parent is not None and parent.node_class in {
                NodeClass.OBJECT_TYPE,
                NodeClass.VARIABLE_TYPE,
                NodeClass.INTERFACE,
            }:
                return True
            pending.extend(self._hierarchical_parents.get(parent_id, ()))
        return False

    def _check_reference_type_hierarchy(self, report: ValidationReport) -> None:
        names: dict[QualifiedName, list[ExpandedNodeId]] = {}
        for node in self._model.iter_nodes():
            if node.node_class is not NodeClass.REFERENCE_TYPE:
                continue
            names.setdefault(node.browse_name, []).append(node.node_id)
            symmetric_raw = node.attributes.get("Symmetric", "false")
            symmetric = _boolean_attribute(symmetric_raw)
            if symmetric is None:
                report.errors.append(
                    Finding(
                        "REFTYPE_SYMMETRIC_INVALID",
                        f"ReferenceType {node.browse_name.name} Symmetric must be Boolean",
                        node.node_id,
                    )
                )
            elif symmetric is True and node.inverse_name is not None:
                report.errors.append(
                    Finding(
                        "REFTYPE_SYMMETRIC_INVERSE_NAME_FORBIDDEN",
                        f"symmetric ReferenceType {node.browse_name.name} shall not have an "
                        "InverseName",
                        node.node_id,
                    )
                )
            elif symmetric is False and not node.inverse_name:
                report.errors.append(
                    Finding(
                        "REFTYPE_INVERSE_NAME_MISSING",
                        f"non-symmetric ReferenceType {node.browse_name.name} has no InverseName",
                        node.node_id,
                    )
                )
            bases = self._bases_of(node)
            base_count = self._subtype_reference_count(node)
            if node.node_id == REFERENCE_TYPE_ROOT and base_count:
                report.errors.append(
                    Finding(
                        "REFTYPE_ROOT_HAS_SUPERTYPE",
                        "the References root ReferenceType cannot have a HasSubtype supertype",
                        node.node_id,
                    )
                )
            if base_count > 1:
                report.errors.append(
                    Finding(
                        "REFTYPE_SUPERTYPE_MULTIPLE",
                        f"reference type {node.browse_name.name} has multiple "
                        "HasSubtype supertypes",
                        node.node_id,
                    )
                )
            if not bases and node.node_id != REFERENCE_TYPE_ROOT:
                report.errors.append(
                    Finding(
                        "REFTYPE_SUPERTYPE_MISSING",
                        f"reference type {node.browse_name.name} has no HasSubtype supertype",
                        node.node_id,
                    )
                )
            for parent in bases:
                target = self._resolve(parent)
                if target is not None and target.node_class is not NodeClass.REFERENCE_TYPE:
                    report.errors.append(
                        Finding(
                            "REFTYPE_BASE_CLASS_MISMATCH",
                            f"reference type {node.browse_name.name} "
                            f"has non-reference-type base {parent}",
                            node.node_id,
                        )
                    )
                elif target is not None:
                    parent_symmetric = _boolean_attribute(target.attributes.get("Symmetric"))
                    parent_abstract = _boolean_attribute(
                        target.attributes.get("IsAbstract", "false")
                    )
                    if (
                        not parent_abstract
                        and
                        symmetric is not None
                        and parent_symmetric is not None
                        and symmetric != parent_symmetric
                    ):
                        report.errors.append(
                            Finding(
                                "REFTYPE_SYMMETRY_CHANGED",
                                f"ReferenceType {node.browse_name.name} changes the Symmetric "
                                f"attribute of {target.browse_name.name}",
                                node.node_id,
                            )
                        )
        for name, node_ids in names.items():
            if len(node_ids) > 1:
                for node_id in node_ids:
                    report.errors.append(
                        Finding(
                            "REFTYPE_BROWSENAME_DUPLICATE",
                            f"ReferenceType BrowseName {name.name!r} is not unique",
                            node_id,
                        )
                    )

    def _bases_of(self, node: UANode) -> list[ExpandedNodeId]:
        """The bases a node names, in the direction official documents write them.

        A subtype states its base with a *reversed* ``HasSubtype`` reference
        (``IsForward="false"`), because the forward direction runs from base to subtype.
        A forward reference is declared by the base and names a subtype instead.
        """
        bases = [
            ref.target for ref in node.references
            if ref.type_name == "HasSubtype" and not ref.is_forward
        ]
        bases.extend(self._forward_bases.get(node.node_id, []))
        return list(dict.fromkeys(bases))

    def _subtype_reference_count(self, node: UANode) -> int:
        """Count HasSubtype base declarations without double-counting bidirectional pairs."""
        local: dict[ExpandedNodeId, int] = {}
        for reference in node.references:
            if reference.type_name == "HasSubtype" and not reference.is_forward:
                local[reference.target] = local.get(reference.target, 0) + 1
        forward: dict[ExpandedNodeId, int] = {}
        for base_id in self._forward_bases.get(node.node_id, []):
            forward[base_id] = forward.get(base_id, 0) + 1
        return sum(max(local.get(base_id, 0), forward.get(base_id, 0))
                   for base_id in local.keys() | forward.keys())

    def _check_subtype_hierarchy(self, report: ValidationReport) -> None:
        for node in self._model.iter_nodes():
            if not node.node_class.is_type:
                continue
            if node.node_class in {NodeClass.OBJECT_TYPE, NodeClass.VARIABLE_TYPE}:
                abstract_raw = node.attributes.get("IsAbstract", "false")
                if _boolean_attribute(abstract_raw) is None:
                    report.errors.append(
                        Finding(
                            "TYPE_ABSTRACTNESS_INVALID",
                            f"{node.node_class.value} {node.browse_name.name} IsAbstract must be "
                            "Boolean",
                            node.node_id,
                        )
                    )
            bases = self._bases_of(node)
            if node.node_class is NodeClass.INTERFACE and not bases:
                continue  # interfaces are standalone by definition
            root = _TYPE_HIERARCHY_ROOTS.get(node.node_class)
            base_count = self._subtype_reference_count(node)
            if root is not None and node.node_id == root and base_count:
                report.errors.append(
                    Finding(
                        "TYPE_HIERARCHY_ROOT_HAS_SUPERTYPE",
                        f"root {node.node_class.value} {node.browse_name.name} cannot have a "
                        "HasSubtype supertype",
                        node.node_id,
                    )
                )
            if not bases and root is not None and node.node_id != root:
                report.errors.append(
                    Finding(
                        "SUBTYPE_SUPERTYPE_MISSING",
                        f"{node.node_class.value} {node.browse_name.name} has no HasSubtype "
                        "supertype",
                        node.node_id,
                    )
                )
            if node.node_class in {
                NodeClass.OBJECT_TYPE,
                NodeClass.VARIABLE_TYPE,
                NodeClass.DATA_TYPE,
            } and base_count > 1:
                report.errors.append(
                    Finding(
                        "SUBTYPE_SUPERTYPE_MULTIPLE",
                        f"{node.node_class.value} {node.browse_name.name} has multiple "
                        "HasSubtype supertypes",
                        node.node_id,
                    )
                )
            for base in bases:
                target = self._resolve(base)
                if target is None:
                    if base in _TYPE_HIERARCHY_ROOTS.values():
                        continue  # Standard hierarchy roots may be omitted from a reduction.
                    if (
                        node.node_class is NodeClass.DATA_TYPE
                        and
                        base.namespace == UA_NAMESPACE_URI
                        and base.identifier.numeric in _STANDARD_DATA_TYPE_NUMBERS
                    ):
                        continue  # Standard DataTypes may be omitted from a reduced model.
                    if self._is_external(base):
                        continue  # the base comes with the externalized model
                    report.errors.append(
                        Finding(
                            "SUBTYPE_BASE_MISSING",
                            f"{node.browse_name.name} inherits {base}, which was removed",
                            node.node_id,
                        )
                    )
                    continue
                if target.node_class is not node.node_class:
                    report.errors.append(
                        Finding(
                            "SUBTYPE_CLASS_MISMATCH",
                            f"{node.browse_name.name} ({node.node_class.value}) inherits "
                            f"{target.browse_name.name} ({target.node_class.value})",
                            node.node_id,
                        )
                    )
            if self._has_subtype_cycle(node):
                report.errors.append(
                    Finding(
                        "SUBTYPE_CYCLE",
                        f"inheritance cycle through {node.browse_name.name}",
                        node.node_id,
                    )
                )

    def _check_subtype_participants(self, report: ValidationReport) -> None:
        """HasSubtype connects type nodes only; instances never participate (§5.3.3.3).

        Subtyping is a relation between types — instances are typed through
        HasTypeDefinition instead — so a HasSubtype declaration involving an
        Object/Variable/Method/View misuses the reference in either direction.
        Unresolvable endpoints are judged by the reference-target validation; the
        same logical edge declared from both sides is reported once.
        """
        seen_pairs: set[frozenset[ExpandedNodeId]] = set()
        for node in self._model.iter_nodes():
            for reference in node.references:
                if reference.type_name != "HasSubtype":
                    continue
                pair = frozenset((node.node_id, reference.target))
                if pair in seen_pairs:
                    continue
                seen_pairs.add(pair)
                endpoints = (
                    (node.node_id, reference.target)
                    if reference.is_forward
                    else (reference.target, node.node_id)
                )
                instances = [
                    (endpoint_id, endpoint)
                    for endpoint_id in endpoints
                    if (endpoint := self._resolve(endpoint_id)) is not None
                    and endpoint.node_class.is_instance
                ]
                if not instances:
                    continue
                named = ", ".join(
                    f"{endpoint.browse_name.name} ({endpoint_id})"
                    for endpoint_id, endpoint in instances
                )
                report.errors.append(
                    Finding(
                        "SUBTYPE_INSTANCE_FORBIDDEN",
                        f"HasSubtype involves instance node(s) {named}; only type nodes "
                        "can be subtypes",
                        node.node_id,
                    )
                )

    def _has_subtype_cycle(self, start: UANode) -> bool:
        # Inheritance is a graph, not a chain: a node may declare several bases (and
        # bases can be declared from either side), so a cycle may hide behind *any* of
        # them.  An explicit stack keeps deep chains from hitting the recursion limit;
        # a shared "visited" set keeps diamonds linear, and only a node on the current
        # path means a cycle.
        visited: set[ExpandedNodeId] = set()
        path: set[ExpandedNodeId] = set()
        pending: list[tuple[ExpandedNodeId, bool]] = [(start.node_id, True)]
        while pending:
            node_id, enter = pending.pop()
            if not enter:
                path.discard(node_id)
                continue
            if node_id in path:
                return True
            if node_id in visited:
                continue
            visited.add(node_id)
            path.add(node_id)
            pending.append((node_id, False))  # leave the path once the bases are done
            node = self._resolve(node_id)
            if node is None:
                continue
            pending.extend((base, True) for base in self._bases_of(node))
        return False

    def _check_encoding_references(self, report: ValidationReport) -> None:
        for node in self._model.iter_nodes():
            if not isinstance(node, UADataType) or node.role is NodeRole.ENCODING:
                continue
            encodings = [ref.target for ref in node.references if ref.type_name == "HasEncoding"]
            for encoding_id in encodings:
                encoding = self._resolve(encoding_id)
                if encoding is None:
                    if self._is_external(encoding_id):
                        continue  # the encoding comes with the externalized model
                    report.errors.append(
                        Finding(
                            "ENCODING_MISSING",
                            f"{node.browse_name.name} declares encoding {encoding_id}, "
                            "which was removed",
                            node.node_id,
                        )
                    )
                    continue
                if not isinstance(encoding, UADataType):
                    # Newer documents point HasEncoding at the standard Default Binary /
                    # Default XML / Default JSON objects instead of a datatype per type.
                    is_standard_object = (
                        encoding.node_class is NodeClass.OBJECT
                        and encoding.browse_name.name in DEFAULT_ENCODING_NAMES
                    )
                    if not is_standard_object:
                        report.errors.append(
                            Finding(
                                "ENCODING_CLASS_MISMATCH",
                                f"encoding {encoding_id} of {node.browse_name.name} "
                                "is not an Encoding node",
                                node.node_id,
                            )
                        )
                    continue
                if not encoding.is_encoding:
                    report.errors.append(
                        Finding(
                            "ENCODING_CLASS_MISMATCH",
                            f"encoding {encoding_id} of {node.browse_name.name} "
                            "is not an Encoding node",
                            node.node_id,
                        )
                    )

    def _check_namespace_links(self, report: ValidationReport) -> None:
        used = self._model.referenced_namespaces()
        declared = set(self._model.namespaces)
        for uri in sorted(used - declared - self._external):
            report.warnings.append(
                Finding("NAMESPACE_NOT_DECLARED", f"namespace {uri} is used but not declared")
            )
        for info in self._model.models.values():
            for required in info.required_models:
                if required != UA_NAMESPACE_URI and required not in declared:
                    report.errors.append(
                        Finding(
                            "REQUIRED_MODEL_URI_NOT_DECLARED",
                            f"RequiredModel URI {required} is not in the NamespaceUris table",
                        )
                    )
                if required not in self._model.models:
                    wording = (
                        "which is externalized and not loaded — the importing application "
                        "has to make it available"
                        if required in self._external
                        else "which is not loaded"
                    )
                    report.warnings.append(
                        Finding(
                            "REQUIRED_MODEL_MISSING",
                            f"model {info.namespace_uri} requires {required}, {wording}",
                        )
                    )

    def _check_required_model_cycles(self, report: ValidationReport) -> None:
        """Detect cycles using only explicit RequiredModel metadata, never namespace refs."""
        models = self._model.models
        active: list[str] = []
        active_positions: dict[str, int] = {}
        visited: set[str] = set()
        unknown_edges: set[tuple[str, str]] = set()
        reported_cycles: set[frozenset[str]] = set()

        def visit(uri: str) -> None:
            visited.add(uri)
            active_positions[uri] = len(active)
            active.append(uri)
            for dependency in sorted(set(models[uri].required_models)):
                if dependency not in models:
                    edge = (uri, dependency)
                    if edge not in unknown_edges:
                        unknown_edges.add(edge)
                        report.indeterminate.append(
                            Finding(
                                "REQUIRED_MODEL_CYCLE_INDETERMINATE",
                                f"cannot rule out a RequiredModel cycle through unloaded "
                                f"dependency {dependency} required by {uri}",
                            )
                        )
                    continue
                if dependency in active_positions:
                    cycle = [*active[active_positions[dependency] :], dependency]
                    cycle_nodes = frozenset(cycle[:-1])
                    if cycle_nodes not in reported_cycles:
                        reported_cycles.add(cycle_nodes)
                        report.errors.append(
                            Finding(
                                "REQUIRED_MODEL_CYCLE",
                                "RequiredModel dependencies form a circular path: "
                                + " -> ".join(cycle),
                            )
                        )
                elif dependency not in visited:
                    visit(dependency)
            active.pop()
            del active_positions[uri]

        for uri in sorted(models):
            if uri not in visited:
                visit(uri)

    def _check_external_dependencies(self, report: ValidationReport) -> None:
        """What the document states about the models it does not ship.

        Externalizing a model is a promise to the consumer, so validation reports the
        promise instead of implying the dependency came along in the file: the namespace
        must actually be referenced, the document should name it as a ``RequiredModel``,
        and what is known about its version is stated — otherwise this is reported as
        missing metadata rather than silently treated as bundled.
        """
        if not self._external:
            return
        stated = {uri for info in self._model.models.values() for uri in info.required_models}
        source = self._source or self._model
        referenced: set[str] = set()
        for node in self._model.iter_nodes():
            referenced.update(identifier.namespace for identifier in referenced_identifiers(node))
        shipped_namespaces = {node.node_id.namespace for node in self._model.iter_nodes()}
        referenced.update(
            permission.role_id.namespace
            for info in self._model.models.values()
            if info.namespace_uri in shipped_namespaces
            for permission in info.role_permissions
        )
        for uri in sorted(self._external):
            if uri not in referenced:
                report.warnings.append(
                    Finding(
                        "EXTERNAL_MODEL_UNUSED",
                        f"external model {uri} is declared but nothing in this document "
                        "references it",
                    )
                )
                continue
            if uri not in stated:
                report.warnings.append(
                    Finding(
                        "EXTERNAL_MODEL_NOT_DECLARED",
                        f"namespace {uri} is referenced and externalized, but no "
                        "RequiredModel entry states the dependency; the file only carries "
                        "the URI in NamespaceUris",
                    )
                )
            if not any(node.node_id.namespace == uri for node in source.iter_nodes()):
                finding = Finding(
                    "EXTERNAL_MODEL_NOT_LOADED",
                    f"external model {uri} was not loaded, so its declarations could not "
                    "be checked and its nodes are relied on from the consumer",
                )
                report.warnings.append(finding)
                report.indeterminate.append(finding)
            version, _date = self._known_metadata_for(uri)
            if version is None:
                report.warnings.append(
                    Finding(
                        "EXTERNAL_MODEL_VERSION_UNKNOWN",
                        f"external model {uri} has no known Version, so the output states the "
                        "dependency without version metadata",
                    )
                )

    def _known_metadata_for(self, uri: str) -> tuple[str | None, str | None]:
        """The version and publication date this document knows about a model, if any.

        A model whose declarations are not in the file is known through the loaded model
        or through the ``RequiredModel`` child that states it — a plain ``NamespaceUris``
        entry carries no version information in ``UANodeSet.xsd``.
        """
        info = self._model.models.get(uri)
        if info is not None and info.version:
            return info.version, info.publication_date
        for model in self._model.models.values():
            for entry in model.required_model_entries:
                if entry.namespace_uri == uri and entry.version:
                    return entry.version, entry.publication_date
        namespace = self._model.namespaces.get(uri)
        if namespace is not None and namespace.version:
            return namespace.version, namespace.publication_date
        return None, None

    def _check_namespace_subset_markers(self, report: ValidationReport) -> None:
        """A namespace that lost nodes must say so — but only if it can.

        ``IsNamespaceSubset`` is a property of the namespace metadata object, so a
        reduction that drops that object leaves the flag unstated.  That is not an
        invalid file, but the export would silently look like a complete namespace.
        """
        if self._source is None:
            return
        for uri, (subset, marker_present) in sorted(
            marked_namespaces(self._source, set(self._model.nodes)).items()
        ):
            if subset and not marker_present:
                report.warnings.append(
                    Finding(
                        "NAMESPACE_METADATA_MISSING",
                        f"namespace {uri} was reduced but its NamespaceMetadata object, "
                        "and with it IsNamespaceSubset, was dropped",
                    )
                )

    def assert_valid(self) -> ValidationReport:
        report = self.validate()
        if not report.ok:
            raise ValidationError(
                f"reduced model is semantically invalid: {report.summary()}", report
            )
        return report


def _array_component_name(source_name: str, target_name: str, rank: int) -> bool:
    """§7.22.2: an exposed array entry is named ``<Source>[dim]…``, one bracket per dimension."""
    pattern = re.compile(rf"{re.escape(source_name)}(?:\[\d+\]){{{rank}}}")
    return pattern.fullmatch(target_name) is not None


def declared_external_namespaces(model: SemanticModel) -> ExternalSet:
    """The models a document depends on but declares no node declarations for.

    A ``RequiredModel`` entry states a dependency the file itself does not ship, so its
    namespace may legitimately hold reference targets.  Nothing outside such a declared
    dependency may be referenced: an identifier that points at a namespace neither
    declared here nor required stays an error.
    """
    shipped = {node_id.namespace for node_id in model.nodes}
    required = {uri for info in model.models.values() for uri in info.required_models}
    return frozenset(uri for uri in required if uri not in shipped)


def validate_model(
    model: SemanticModel,
    external: ExternalSet = frozenset(),
    *,
    model_version_required: bool | None = None,
) -> ValidationReport:
    """Validate a semantic model (used by CLI and tests).

    ``external`` is the set of models the document deliberately does not ship; the CLI
    derives it from the file itself with :func:`declared_external_namespaces`.
    """
    return SemanticValidator(
        model,
        external=external,
        model_version_required=model_version_required,
    ).validate()
