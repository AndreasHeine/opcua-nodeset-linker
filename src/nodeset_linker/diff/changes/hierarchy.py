"""Supertypes, type definitions and interface gaps (§3.2.9-§3.2.15).


Part of the semantic diff engine; see :mod:`nodeset_linker.diff.engine` for the dispatcher.
"""

from __future__ import annotations

from collections.abc import Mapping

from nodeset_linker.diff.changes.common import (
    _MEMBER_KIND_LABELS,
    _NO_MOVES,
    UA_EVENT_BASE_NAME,
    UA_HIERARCHICAL_REFERENCE_NAME,
    _is_explicitly_mandatory,
    _lookup,
    _reference_label,
    _resolve,
    _target_label,
)
from nodeset_linker.diff.changes.definitions import (
    _enum_clashes,
    _field_contract,
    _members,
    _spell_field,
)
from nodeset_linker.diff.identity import (
    identity_text,
    reference_name,
)
from nodeset_linker.diff.index import ModelIndex
from nodeset_linker.diff.model import (
    Change,
)
from nodeset_linker.diff.rules import RuleVerdict, verdict
from nodeset_linker.graph.engine import OWNERSHIP_REFERENCES
from nodeset_linker.models.identifiers import UA_NAMESPACE_URI, ExpandedNodeId
from nodeset_linker.models.node import (
    UADataType,
    UANode,
    UAVariable,
    UAVariableType,
)
from nodeset_linker.models.node_class import NodeClass


def _hierarchy_changes(
    old_node: UANode,
    new_node: UANode,
    old: ModelIndex,
    new: ModelIndex,
    moved: Mapping[str, str] = _NO_MOVES,
) -> list[Change]:
    """Where a node sits in its hierarchy: base type, type definition, parent, interfaces.

    A target that only moved identifier is resolved through the paired move, so a renumbered
    base type or interface is not reported as a hierarchy move (§3.2.9, §3.2.17).
    """
    back = {new_text: old_text for old_text, new_text in moved.items()}
    changes: list[Change] = []
    old_base = _base_type(old_node)
    new_base = _base_type(new_node)
    inserted = _inserted_supertype(new_node, old, new)
    if _resolve(old_base or "", moved) != _resolve(new_base or "", moved):
        changes.append(
            _supertype_change(old_node, new_node, old, new, old_base, new_base, inserted)
        )
        changes.extend(_supertype_gap_changes(new_node, inserted, new))
    for attribute, subject in (
        ("type_definition", "HasTypeDefinition"),
        ("parent_node_id", "ParentNodeId"),
    ):
        old_value = getattr(old_node, attribute, None)
        new_value = getattr(new_node, attribute, None)
        if old_value == new_value:
            continue
        if old_value is not None and new_value is not None and _resolve(
            identity_text(old_value), moved
        ) == _resolve(identity_text(new_value), moved):
            continue
        rule = (
            _type_definition_verdict(old_node, new_node, old_value, new_value, new)
            if attribute == "type_definition"
            else verdict("hierarchy_move")
        )
        changes.append(
            Change(
                area="hierarchy",
                kind="moved",
                subject=subject,
                old=_reference_label(old, old_value),
                new=_reference_label(new, new_value),
                verdict=rule,
            )
        )
    old_interfaces = {_resolve(target, moved) for target in _interface_targets(old_node)}
    new_interfaces = {_resolve(target, moved) for target in _interface_targets(new_node)}
    for target in sorted(old_interfaces - new_interfaces):
        original = back.get(target, target)
        changes.append(
            Change(
                area="hierarchy",
                kind="removed",
                subject=f"HasInterface -> {_target_label(old, original, True)}",
                old="HasInterface",
                verdict=verdict("interface_removed"),
            )
        )
    for target in sorted(new_interfaces - old_interfaces):
        changes.append(
            Change(
                area="hierarchy",
                kind="added",
                subject=f"HasInterface -> {_target_label(new, target, True)}",
                new="HasInterface",
                verdict=verdict("interface_added"),
            )
        )
        changes.extend(_interface_gap_changes(new_node, target, new))
    old_children = {_resolve(target, moved) for target in _subtype_children(old_node)}
    new_children = {_resolve(target, moved) for target in _subtype_children(new_node)}
    for target in sorted(old_children - new_children):
        original = back.get(target, target)
        changes.append(
            Change(
                area="hierarchy",
                kind="removed",
                subject=f"HasSubtype -> {_target_label(old, original, True)}",
                old="HasSubtype",
                verdict=verdict("hierarchy_move"),
            )
        )
    for target in sorted(new_children - old_children):
        changes.append(
            Change(
                area="hierarchy",
                kind="added",
                subject=f"HasSubtype -> {_target_label(new, target, True)}",
                new="HasSubtype",
                verdict=verdict("subtype_inserted"),
            )
        )
    return changes

def _inserted_supertype(new_node: UANode, old: ModelIndex, new: ModelIndex) -> UANode | None:
    """The supertype a node now inherits from, when that type did not exist before (§3.2.9)."""
    new_base = _base_type(new_node)
    if new_base is None or _lookup(old, new_base) is not None:
        return None
    return _lookup(new, new_base)

def _supertype_change(
    old_node: UANode,
    new_node: UANode,
    old: ModelIndex,
    new: ModelIndex,
    old_base: str | None,
    new_base: str | None,
    inserted: UANode | None,
) -> Change:
    """A changed HasSubtype: a move inside the hierarchy, or a new type inserted above it."""
    if old_node.node_class is NodeClass.REFERENCE_TYPE:
        if _is_hierarchical(old_node, old) != _is_hierarchical(new_node, new):
            rule, kind = verdict("rt_hierarchy_moved"), "moved"
        elif inserted is not None:
            rule, kind = verdict("rt_new_in_hierarchy"), "inserted"
        else:
            rule, kind = verdict("hierarchy_move"), "moved"
    elif inserted is None:
        rule, kind = verdict("hierarchy_move"), "moved"
    elif new_base is not None and _reaches(new, new_base, UA_EVENT_BASE_NAME):
        rule, kind = verdict("event_hierarchy_inserted"), "inserted"
    else:
        rule, kind = verdict("hierarchy_inserted"), "inserted"
    return Change(
        area="hierarchy",
        kind=kind,
        subject="HasSubtype",
        old=_target_label(old, old_base, False) if old_base else None,
        new=_target_label(new, new_base, False) if new_base else None,
        verdict=rule,
    )

def _supertype_gap_changes(
    subtype: UANode, supertype: UANode | None, new: ModelIndex
) -> list[Change]:
    """What a new supertype fails to carry for an existing subtype (§3.2.10, §3.2.9)."""
    if supertype is None:
        return []
    if not isinstance(subtype, UADataType) or not isinstance(supertype, UADataType):
        return []
    label = new.label(supertype.node_id)
    changes = [
        Change(
            area="hierarchy",
            kind="supertype_incomplete",
            new=f"{label} does not define {gap}",
            verdict=verdict("supertype_incomplete"),
        )
        for gap in _missing_members(supertype, subtype, new)
    ]
    missing = _mandatory_declaration_names(subtype, new) - _mandatory_declaration_names(
        supertype, new
    )
    changes.extend(
        Change(
            area="hierarchy",
            kind="supertype_incomplete",
            new=f"{label} does not make {gap} mandatory",
            verdict=verdict("supertype_incomplete"),
        )
        for gap in sorted(missing)
    )
    changes.extend(
        Change(
            area="hierarchy",
            kind="enum_conflict",
            new=f"{label}: {clash}",
            verdict=verdict("supertype_enum_conflict"),
        )
        for clash in _enum_clashes(supertype, subtype)
    )
    return changes

def _missing_members(supertype: UADataType, subtype: UADataType, index: ModelIndex) -> list[str]:
    """Members the subtype already had that the new supertype does not define (§3.2.10)."""
    supertype_definition = supertype.definition
    subtype_definition = subtype.definition
    if supertype_definition is None or subtype_definition is None:
        return []
    if supertype_definition.kind != subtype_definition.kind:
        return []
    if subtype_definition.kind == "Structure":
        fields = {item.name: item for item in supertype_definition.fields}
        return [
            (
                f"field {item.name}"
                if item.name not in fields
                else f"field {item.name} as {_spell_field(item, index)}"
            )
            for item in subtype_definition.fields
            if item.name not in fields
            or _field_contract(fields[item.name]) != _field_contract(item)
        ]
    carried = {member.name for member in _members(supertype_definition)}
    label = _MEMBER_KIND_LABELS[subtype_definition.kind]
    return [
        f"{label} {member.name}"
        for member in _members(subtype_definition)
        if member.name not in carried
    ]

def _type_definition_verdict(
    old_node: UANode,
    new_node: UANode,
    old_value: ExpandedNodeId | None,
    new_value: ExpandedNodeId | None,
    new: ModelIndex,
) -> RuleVerdict:
    """§3.2.13: an InstanceDeclaration may move to a subtype only when that adds nothing."""
    if old_value is None or new_value is None:
        return verdict("typedefinition_moved")
    old_text = identity_text(old_value)
    new_text = identity_text(new_value)
    old_type = _lookup(new, old_text)
    new_type = _lookup(new, new_text)
    if old_type is None or new_type is None:
        return verdict("typedefinition_moved")
    if old_text not in _ancestors(new, new_text):
        return verdict("typedefinition_moved")
    if _mandatory_declaration_names(new_type, new) - _mandatory_declaration_names(old_type, new):
        return verdict("typedefinition_moved")
    if _refines_data_type(old_node, new_node, new):
        return verdict("typedefinition_moved")
    return verdict("typedefinition_refined")

def _refines_data_type(old_node: UANode, new_node: UANode, new: ModelIndex) -> bool:
    """Whether a Variable moved onto a subtype of its DataType (§3.2.13, §3.2.12)."""
    if not isinstance(old_node, UAVariable | UAVariableType):
        return False
    if not isinstance(new_node, UAVariable | UAVariableType):
        return False
    if old_node.data_type is None or new_node.data_type is None:
        return False
    if new_node.data_type == old_node.data_type:
        return False
    return identity_text(old_node.data_type) in _ancestors(new, identity_text(new_node.data_type))

def _interface_gap_changes(node: UANode, interface_target: str, new: ModelIndex) -> list[Change]:
    """Mandatory declarations an added Interface brings that the type did not have (§3.2.3)."""
    interface = _lookup(new, interface_target)
    if interface is None:
        return []
    gaps = _mandatory_declaration_names(interface, new) - _mandatory_declaration_names(node, new)
    if not gaps:
        return []
    label = new.label(interface.node_id)
    return [
        Change(
            area="hierarchy",
            kind="interface_gap",
            new=f"{label} makes {gap} mandatory",
            verdict=verdict("interface_mandatory_added"),
        )
        for gap in sorted(gaps)
    ]

def _mandatory_declaration_names(node: UANode, index: ModelIndex) -> set[str]:
    """The declarations a type requires, so a rule can tell whether one was added (§3.2.1)."""
    return _declaration_names(node, index, mandatory_only=True)

def _declaration_names(node: UANode, index: ModelIndex, *, mandatory_only: bool) -> set[str]:
    """BrowseNames of the declarations a type carries, inherited ones included (§3.2.3).

    Walks the ownership edges the semantic graph follows and climbs the HasSubtype edges, so
    a type is judged against everything its instances actually see.  Nodes of the OPC UA
    namespace declare no modelling rules and are left out.
    """
    names: set[str] = set()
    seen: set[str] = set()
    pending = [node]
    while pending:
        current = pending.pop()
        own = identity_text(current.node_id)
        if own in seen:
            continue
        seen.add(own)
        for reference in current.references:
            name = reference_name(reference)
            target = identity_text(reference.target)
            if name in OWNERSHIP_REFERENCES and reference.is_forward:
                child = _lookup(index, target)
                if child is None or child.node_id.namespace == UA_NAMESPACE_URI:
                    continue
                if not mandatory_only or _is_explicitly_mandatory(child):
                    names.add(child.browse_name.name)
                pending.append(child)
            elif name == "HasSubtype" and not reference.is_forward:
                parent = _lookup(index, target)
                if parent is not None:
                    pending.append(parent)
    return names

def _supertypes(index: ModelIndex, identity_text: str) -> tuple[str, ...]:
    """Identity texts of the types a node inherits from (§3.2.9, §3.2.15)."""
    return index.supertypes.get(identity_text, ())

def _ancestors(index: ModelIndex, identity_text: str) -> set[str]:
    """Every type above a node, transitively; a cycle in the model stops at the first repeat."""
    seen: set[str] = set()
    pending = list(_supertypes(index, identity_text))
    while pending:
        current = pending.pop()
        if current in seen:
            continue
        seen.add(current)
        pending.extend(_supertypes(index, current))
    return seen

def _reaches(index: ModelIndex, identity_text: str, browse_name: str) -> bool:
    """Whether the supertype chain of a node reaches a named OPC UA type (§3.2.9, §3.2.15)."""
    for ancestor in _ancestors(index, identity_text):
        node = _lookup(index, ancestor)
        if (
            node is not None
            and node.node_id.namespace == UA_NAMESPACE_URI
            and node.browse_name.name == browse_name
        ):
            return True
    return False

def _is_hierarchical(node: UANode, index: ModelIndex) -> bool:
    """Whether a ReferenceType inherits HierarchicalReference (§3.2.15), which decides filtering."""
    return _reaches(index, identity_text(node.node_id), UA_HIERARCHICAL_REFERENCE_NAME)

def _base_type(node: UANode) -> str | None:
    """Identity text of the type a node inherits from; a subtype declares it as inverse."""
    for ref in node.references:
        if reference_name(ref) == "HasSubtype" and not ref.is_forward:
            return identity_text(ref.target)
    return None

def _interface_targets(node: UANode) -> set[str]:
    """Identity texts of the Interfaces a type implements."""
    return {
        identity_text(ref.target)
        for ref in node.references
        if reference_name(ref) == "HasInterface"
    }

def _subtype_children(node: UANode) -> set[str]:
    """Identity texts of the subtypes a type declares forward (§3.2.9, §3.2.15)."""
    return {
        identity_text(ref.target)
        for ref in node.references
        if reference_name(ref) == "HasSubtype" and ref.is_forward
    }

