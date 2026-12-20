"""Node-level changes: attributes, modelling rules, variables and methods (§3.2.4-§5).


Part of the semantic diff engine; see :mod:`nodeset_linker.diff.engine` for the dispatcher.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from nodeset_linker.diff.changes.common import (
    _NO_MOVES,
    _joined,
    _label,
    _normalized,
    _qualified_name,
    _reference_label,
    _same_target,
    _semantic_attributes,
    _text,
)
from nodeset_linker.diff.changes.definitions import _definition_changes
from nodeset_linker.diff.changes.hierarchy import _hierarchy_changes
from nodeset_linker.diff.changes.references import _reference_changes
from nodeset_linker.diff.identity import (
    Identity,
    identity,
    identity_text,
    reference_name,
)
from nodeset_linker.diff.index import ModelIndex
from nodeset_linker.diff.model import (
    Change,
    NodeModification,
)
from nodeset_linker.diff.rules import RuleContext, verdict
from nodeset_linker.models.dependency import MandatoryLevel
from nodeset_linker.models.identifiers import ExpandedNodeId
from nodeset_linker.models.node import (
    UANode,
    UAVariable,
    UAVariableType,
    mandatory_level_of,
)
from nodeset_linker.models.node_class import NodeClass, NodeRole


def _modified_nodes(
    shared: list[Identity],
    old_index: ModelIndex,
    new_index: ModelIndex,
    moved: Mapping[str, str] = _NO_MOVES,
) -> list[NodeModification]:
    modifications: list[NodeModification] = []
    for node_identity in shared:
        node = new_index.nodes[node_identity]
        changes = _node_changes(old_index.nodes[node_identity], node, old_index, new_index, moved)
        if not changes:
            continue
        modifications.append(
            NodeModification(
                label=_label(node),
                node_id=node.node_id,
                node_class=node.node_class.value,
                namespace=new_index.alias(node.node_id.namespace),
                namespace_uri=node.node_id.namespace,
                changes=changes,
            )
        )
    modifications.sort(key=lambda entry: entry.label)
    return modifications

def _node_changes(
    old_node: UANode,
    new_node: UANode,
    old: ModelIndex,
    new: ModelIndex,
    moved: Mapping[str, str] = _NO_MOVES,
) -> list[Change]:
    """Every semantic difference between two versions of one node."""
    changes: list[Change] = []
    if old_node.node_class is not new_node.node_class:
        changes.append(
            Change(
                area="node",
                kind="node_class",
                old=old_node.node_class.value,
                new=new_node.node_class.value,
                verdict=verdict("node_class"),
            )
        )
    old_name = _qualified_name(old_node.browse_name, old)
    new_name = _qualified_name(new_node.browse_name, new)
    if old_name != new_name:
        changes.append(
            Change(
                area="node",
                kind="browse_name",
                old=old_name,
                new=new_name,
                verdict=verdict("browse_name"),
            )
        )
    for attribute, kind in (
        ("display_name", "display_name"),
        ("description", "description"),
        ("documentation", "documentation"),
        ("symbolic_name", "symbolic_name"),
        ("inverse_name", "inverse_name"),
    ):
        old_value = _text(getattr(old_node, attribute, None))
        new_value = _text(getattr(new_node, attribute, None))
        if old_value != new_value:
            changes.append(
                Change(area="node", kind=kind, old=old_value, new=new_value, verdict=verdict(kind))
            )
    if old_node.categories != new_node.categories:
        changes.append(
            Change(
                area="node",
                kind="categories",
                old=_joined(old_node.categories),
                new=_joined(new_node.categories),
                verdict=verdict("categories"),
            )
        )
    old_attributes = _semantic_attributes(old_node)
    new_attributes = _semantic_attributes(new_node)
    for key in sorted({*old_attributes, *new_attributes}):
        if old_attributes.get(key) == new_attributes.get(key):
            continue
        changes.append(
            Change(
                area="node",
                kind="attributes",
                subject=key,
                old=old_attributes.get(key),
                new=new_attributes.get(key),
                verdict=verdict("attributes"),
            )
        )
    old_role_permissions = _role_permission_signature(old_node)
    new_role_permissions = _role_permission_signature(new_node)
    if old_role_permissions != new_role_permissions:
        changes.append(
            Change(
                area="node",
                kind="attributes",
                subject="RolePermissions",
                old=_role_permissions_text(old_node),
                new=_role_permissions_text(new_node),
                verdict=verdict("role_permissions"),
            )
        )
    if _normalized_extension(old_node.extensions_xml) != _normalized_extension(
        new_node.extensions_xml
    ):
        changes.append(
            Change(
                area="node",
                kind="attributes",
                subject="Extensions",
                old=_joined(old_node.extensions_xml) or None,
                new=_joined(new_node.extensions_xml) or None,
                verdict=verdict("extensions"),
            )
        )
    if _value_dependencies(old_node) != _value_dependencies(new_node):
        changes.append(
            Change(
                area="node",
                kind="attributes",
                subject="ValueDependencies",
                old=_spell_dependencies(_value_dependencies(old_node)) or None,
                new=_spell_dependencies(_value_dependencies(new_node)) or None,
                verdict=verdict("value_dependency"),
            )
        )
    symmetric = _symmetric_change(old_node, new_node)
    if symmetric is not None:
        changes.append(symmetric)
    if old_node.is_abstract != new_node.is_abstract:
        changes.append(
            Change(
                area="node",
                kind="is_abstract",
                old=str(old_node.is_abstract),
                new=str(new_node.is_abstract),
                verdict=verdict("is_abstract", RuleContext(now_abstract=new_node.is_abstract)),
            )
        )
    rule = _modelling_rule_change(old_node, new_node)
    if rule is not None:
        changes.append(rule)
    changes.extend(_variable_changes(old_node, new_node, old, new, moved))
    changes.extend(_method_changes(old_node, new_node, old, new, moved))
    changes.extend(_definition_changes(old_node, new_node, old, new, moved))
    changes.extend(_hierarchy_changes(old_node, new_node, old, new, moved))
    changes.extend(_reference_changes(old_node, new_node, old, new, moved))
    return changes

def _modelling_rule_change(old_node: UANode, new_node: UANode) -> Change | None:
    if old_node.modelling_rule is new_node.modelling_rule:
        return None
    tightened = (
        mandatory_level_of(old_node) is MandatoryLevel.OPTIONAL
        and mandatory_level_of(new_node) is MandatoryLevel.MANDATORY
    )
    return Change(
        area="node",
        kind="modelling_rule",
        old=_text(old_node.modelling_rule.value),
        new=_text(new_node.modelling_rule.value),
        verdict=verdict(
            "modelling_rule",
            RuleContext(
                tightened=tightened,
                relaxed=not tightened,
                modelling_rule=new_node.modelling_rule,
            ),
        ),
    )

def _variable_changes(
    old_node: UANode,
    new_node: UANode,
    old: ModelIndex,
    new: ModelIndex,
    moved: Mapping[str, str] = _NO_MOVES,
) -> list[Change]:
    if not isinstance(old_node, UAVariable | UAVariableType) or not isinstance(
        new_node, UAVariable | UAVariableType
    ):
        return []
    if _argument_contract_changed(old_node, new_node, old, new):
        # The method entry carries this break; the argument adds no new information (§3.2.11).
        return []
    changes: list[Change] = []
    if not _same_target(old_node.data_type, new_node.data_type, moved):
        changes.append(
            Change(
                area="node",
                kind="data_type",
                old=old.label(old_node.data_type) if old_node.data_type else None,
                new=new.label(new_node.data_type) if new_node.data_type else None,
                verdict=verdict("data_type"),
            )
        )
    if old_node.value_rank != new_node.value_rank:
        changes.append(
            Change(
                area="node",
                kind="value_rank",
                old=_text(old_node.value_rank),
                new=_text(new_node.value_rank),
                verdict=verdict("value_rank"),
            )
        )
    if old_node.array_dimensions != new_node.array_dimensions:
        changes.append(
            Change(
                area="node",
                kind="array_dimensions",
                old=_joined(old_node.array_dimensions),
                new=_joined(new_node.array_dimensions),
                verdict=verdict("array_dimensions"),
            )
        )
    values_equal = (
        old_node.value_semantics_key == new_node.value_semantics_key
        if old_node.value_semantics_key is not None
        and new_node.value_semantics_key is not None
        else _normalized(old_node.value_xml) == _normalized(new_node.value_xml)
    )
    if not values_equal:
        changes.append(
            Change(
                area="node",
                kind="value",
                old=_normalized(old_node.value_xml) or None,
                new=_normalized(new_node.value_xml) or None,
                verdict=verdict("value"),
            )
        )
    return changes

def _argument_method(node: UANode, index: ModelIndex) -> ExpandedNodeId | None:
    """The method an argument variable is contracted with, by parent or inverse HasProperty."""
    parent = node.parent_node_id
    if parent is not None:
        holder = index.node(parent)
        if holder is not None and holder.node_class is NodeClass.METHOD:
            return parent
    for ref in node.references:
        if reference_name(ref) != "HasProperty" or ref.is_forward:
            continue
        holder = index.node(ref.target)
        if holder is not None and holder.node_class is NodeClass.METHOD:
            return ref.target
    return None

def _argument_contract_changed(
    old_node: UANode, new_node: UANode, old: ModelIndex, new: ModelIndex
) -> bool:
    """Whether the enclosing method already reports this argument variable (§3.2.11).

    An argument's DataType, ValueRank, ArrayDimensions and value list *are* the method
    signature; reporting them on the argument as well would state the same break twice.
    """
    if not isinstance(old_node, UAVariable) or not isinstance(new_node, UAVariable):
        return False
    if old_node.role is not NodeRole.ARGUMENT or new_node.role is not NodeRole.ARGUMENT:
        return False
    if _argument_method(old_node, old) is None or _argument_method(new_node, new) is None:
        return False
    return _argument_contract(old, old_node) != _argument_contract(new, new_node)

def _method_changes(
    old_node: UANode,
    new_node: UANode,
    old: ModelIndex,
    new: ModelIndex,
    moved: Mapping[str, str] = _NO_MOVES,
) -> list[Change]:
    """§3.2.11: a method keeps its arguments, their types, ranks and array dimensions."""
    if old_node.node_class is not NodeClass.METHOD and new_node.node_class is not NodeClass.METHOD:
        return []
    changes: list[Change] = []
    old_args = _method_arguments(old, old_node)
    new_args = _method_arguments(new, new_node)
    for name in sorted(set(old_args) - set(new_args)):
        changes.append(
            Change(
                area="method",
                kind="removed",
                subject=name,
                old=old_args[name],
                verdict=verdict("method_signature"),
            )
        )
    for name in sorted(set(new_args) - set(old_args)):
        changes.append(
            Change(
                area="method",
                kind="added",
                subject=name,
                new=new_args[name],
                verdict=verdict("method_signature"),
            )
        )
    for name in sorted(set(old_args) & set(new_args)):
        if old_args[name] != new_args[name]:
            changes.append(
                Change(
                    area="method",
                    kind="changed",
                    subject=name,
                    old=old_args[name],
                    new=new_args[name],
                    verdict=verdict("method_signature"),
                )
            )
    if not _same_target(
        old_node.method_declaration_id, new_node.method_declaration_id, moved
    ):
        changes.append(
            Change(
                area="method",
                kind="changed",
                subject="MethodDeclarationId",
                old=_reference_label(old, old_node.method_declaration_id),
                new=_reference_label(new, new_node.method_declaration_id),
                verdict=verdict("method_signature"),
            )
        )
    return changes

def _method_arguments(index: ModelIndex, node: UANode) -> dict[str, str]:
    """The argument variables a method is contracted with, keyed by their BrowseName."""
    arguments: dict[str, str] = {}
    for argument_id in index.arguments.get(identity_text(node.node_id), ()):
        argument = index.nodes.get(identity(argument_id))
        if argument is None or not isinstance(argument, UAVariable):
            continue
        arguments[argument.browse_name.name or argument_id.identifier.as_xml()] = (
            _argument_contract(index, argument)
        )
    return arguments

def _argument_contract(index: ModelIndex, argument: UAVariable) -> str:
    """What a caller must pass for one argument."""
    parts = [
        f"DataType={index.label(argument.data_type) if argument.data_type else '-'}",
        f"ValueRank={_text(argument.value_rank) or '-'}",
        f"ArrayDimensions={_joined(argument.array_dimensions) or '-'}",
    ]
    if argument.role is NodeRole.ARGUMENT:
        # The older style spells the whole argument list inside the property value.
        listed = (
            repr(argument.value_semantics_key)
            if argument.value_semantics_key is not None
            else _normalized(argument.value_xml)
        )
        if listed:
            parts.append(f"Arguments={listed}")
    return ", ".join(parts)

def _symmetric_change(old_node: UANode, new_node: UANode) -> Change | None:
    """Symmetric of a ReferenceType shall not change (§3.2.14)."""
    old_value = old_node.attributes.get("Symmetric")
    new_value = new_node.attributes.get("Symmetric")
    if old_value == new_value:
        return None
    return Change(
        area="node",
        kind="attributes",
        subject="Symmetric",
        old=old_value,
        new=new_value,
        verdict=verdict("attributes", RuleContext(symmetric_flip=True)),
    )

def _role_permission_signature(node: UANode) -> tuple[object, ...]:
    """Use resolved RoleIds so document-local namespace reindexing does not change semantics."""
    if node.role_permissions:
        return (
            "resolved",
            *sorted(
                (permission.role_id.as_xml(), permission.permissions)
                for permission in node.role_permissions
            ),
        )
    return ("serialized", *node.role_permissions_xml)


def _role_permissions_text(node: UANode) -> str | None:
    if node.role_permissions:
        return _joined(
            tuple(
                f"{permission.role_id.as_xml()} ({permission.permissions})"
                for permission in node.role_permissions
            )
        ) or None
    return _joined(node.role_permissions_xml) or None


def _normalized_extension(values: Sequence[str]) -> tuple[str, ...]:
    """Extension content with XML formatting removed (§3.2.17).

    Indentation and padding around tags is spelling, not payload: only the content of an
    extension is compared.
    """
    return tuple("".join(value.split()) for value in values)

def _value_dependencies(node: UANode) -> tuple[tuple[str, str], ...]:
    """The distinct semantic targets a value points at (§3.2.17).

    The parser retains the source spelling beside the resolved identifier, but that spelling
    contains document-local namespace indexes. Compare only the resolved identifier so a
    reindexed value remains semantically equal.
    """
    return tuple(
        ("", identifier.as_xml())
        for identifier in sorted(
            {identifier for _, identifier in node.value_dependencies},
            key=ExpandedNodeId.as_xml,
        )
    )

def _spell_dependencies(dependencies: tuple[tuple[str, str], ...]) -> str:
    return ", ".join(
        f"{name} -> {target}" if name else target
        for name, target in sorted(dependencies)
    )

