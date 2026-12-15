"""Pairing moves and the rule verdicts for added and removed nodes (§3.2.1-§3.2.17).


Part of the semantic diff engine; see :mod:`nodeset_linker.diff.engine` for the dispatcher.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from nodeset_linker.diff.changes.common import (
    DEPRECATION_OBJECT_NAME,
    VERSION_SUFFIX,
    _conformance_role,
    _is_deprecated,
    _is_explicitly_mandatory,
    _label,
    _lookup,
    _sort_key,
)
from nodeset_linker.diff.changes.hierarchy import _base_type, _supertypes
from nodeset_linker.diff.changes.nodes import _node_changes
from nodeset_linker.diff.identity import (
    Identity,
    identity,
    identity_parts,
    identity_text,
)
from nodeset_linker.diff.index import ModelIndex
from nodeset_linker.diff.model import (
    Change,
    RenumberedNode,
)
from nodeset_linker.diff.rules import RuleContext, RuleVerdict, verdict
from nodeset_linker.models.dependency import MandatoryLevel
from nodeset_linker.models.identifiers import UA_NAMESPACE_URI
from nodeset_linker.models.node import (
    UANode,
    mandatory_level_of,
)
from nodeset_linker.models.node_class import NodeClass, NodeRole
from nodeset_linker.validator.semantic import ExternalSet


def _entry_verdicts(
    node: UANode,
    index: ModelIndex,
    previous: ModelIndex,
    replacements: Mapping[Identity, RuleVerdict],
) -> tuple[RuleVerdict, ...]:
    """The rule verdicts for a node that appeared in the new model (§3.2.1, §3.2.2, §3.2.9,
    §3.2.15, §11.2.6, §14.3.2)."""
    verdicts = [_base_entry_verdict(node, index, previous)]
    replacement = replacements.get(identity(node.node_id))
    if replacement is not None:
        verdicts.append(replacement)
    if node.node_class is NodeClass.OBJECT and DEPRECATION_OBJECT_NAME.search(
        node.browse_name.name
    ):
        verdicts.append(verdict("deprecation_version"))
    conformance = _conformance_role(node)
    if conformance is not None:
        verdicts.append(verdict("cu_added" if conformance == "cu" else "profile_added"))
    return tuple(verdicts)

def _base_entry_verdict(node: UANode, index: ModelIndex, previous: ModelIndex) -> RuleVerdict:
    """The contract verdict for an added node, before deprecation and replacement context."""
    if _is_added_mandatory_declaration(node):
        return verdict("node_added_mandatory", RuleContext(mandatory_target=True))
    if node.node_class is NodeClass.REFERENCE_TYPE and _reference_type_inside_hierarchy(
        node, index, previous
    ):
        return verdict("rt_new_in_hierarchy")
    if node.node_class.is_type and _base_is_extension(node, index):
        return verdict("subtype_inserted")
    return verdict("node_added", RuleContext(modelling_rule=node.modelling_rule))

def _newly_deprecated(old: ModelIndex, new: ModelIndex, shared: Sequence[Identity]) -> list[UANode]:
    """The nodes this release deprecated — present in both models, marked only in the new one."""
    return [
        new.nodes[node_id]
        for node_id in shared
        if _is_deprecated(new.nodes[node_id]) and not _is_deprecated(old.nodes[node_id])
    ]

def _type_replacements(
    gone: Sequence[UANode], deprecated: Sequence[UANode], added: Sequence[UANode]
) -> dict[Identity, RuleVerdict]:
    """Name the type that replaces a removed or deprecated one (§11.2.6).

    The replacement is recognised by the base name the old type had: ``MachineType`` gains a
    version suffix (``MachineType2``) or an unrelated name.  A subtype of the old type is an
    extension, not a replacement, and is skipped.
    """
    stale = [node for node in [*gone, *deprecated] if node.node_class.is_type]
    verdicts: dict[Identity, RuleVerdict] = {}
    for old_node in stale:
        base = VERSION_SUFFIX.sub("", old_node.browse_name.name)
        matches = [
            node
            for node in added
            if node.node_class is old_node.node_class
            and node.node_id.namespace == old_node.node_id.namespace
            and node.browse_name.name.startswith(base)
            and _base_type(node) != identity_text(old_node.node_id)
        ]
        if len(matches) != 1:
            continue
        numbered = VERSION_SUFFIX.search(matches[0].browse_name.name) is not None
        verdicts[identity(matches[0].node_id)] = verdict(
            "type_replaced_numbered" if numbered else "type_replaced"
        )
    return verdicts

def _reference_type_inside_hierarchy(
    node: UANode, index: ModelIndex, previous: ModelIndex
) -> bool:
    """Whether a new ReferenceType sits between two types that already existed (§3.2.15).

    Adding a ReferenceType at the bottom of the hierarchy is allowed; adding one whose
    supertype already has other subtypes puts it inside the hierarchy, where filtering breaks.
    """
    for parent in _supertypes(index, identity_text(node.node_id)):
        if previous.subtypes.get(parent):
            return True
    return False

def _is_added_mandatory_declaration(node: UANode) -> bool:
    """An InstanceDeclaration that hangs off a type and is not marked Optional (§3.2.1).

    A whole type is not an InstanceDeclaration, so adding a type stays an optional addition
    even though the absence of a modelling rule makes declarations mandatory.
    """
    if not node.node_class.is_instance:
        return False
    if node.parent_node_id is None and node.type_definition is None:
        return False
    return mandatory_level_of(node) is MandatoryLevel.MANDATORY

def _base_is_extension(node: UANode, index: ModelIndex) -> bool:
    """Whether a new type hangs off a companion type of the same release — an inserted subtype."""
    base_identity = _base_type(node)
    if base_identity is None:
        return False
    if identity_parts(base_identity)[0] == UA_NAMESPACE_URI:
        return False
    return _lookup(index, base_identity) is not None

def _pair_renumbering(
    gone: list[Identity],
    fresh: list[Identity],
    old_index: ModelIndex,
    new_index: ModelIndex,
) -> tuple[list[RenumberedNode], list[Identity], list[Identity]]:
    """Pair removed and added nodes that kept namespace, server, BrowseName and node class."""
    removed_groups: dict[tuple[str, str, str, NodeClass], list[Identity]] = {}
    added_groups: dict[tuple[str, str, str, NodeClass], list[Identity]] = {}
    for node_identity in gone:
        key = _move_key(old_index.nodes[node_identity])
        removed_groups.setdefault(key, []).append(node_identity)
    for node_identity in fresh:
        key = _move_key(new_index.nodes[node_identity])
        added_groups.setdefault(key, []).append(node_identity)

    renumbered: list[RenumberedNode] = []
    paired_removed: set[Identity] = set()
    paired_added: set[Identity] = set()
    for key, removed_group in sorted(removed_groups.items()):
        added_group = added_groups.get(key, [])
        # One removed and one added node under the same key is the only unambiguous move;
        # a larger group is paired by position and has to be labelled as a guess.
        confidence = "exact" if len(removed_group) == len(added_group) == 1 else "heuristic"
        pairs = zip(
            sorted(removed_group, key=_sort_key),
            sorted(added_group, key=_sort_key),
            strict=False,
        )
        for old_id, new_id in pairs:
            paired_removed.add(old_id)
            paired_added.add(new_id)
            old_node = old_index.nodes[old_id]
            new_node = new_index.nodes[new_id]
            renumbered.append(
                RenumberedNode(
                    label=_label(new_node),
                    old_node_id=old_node.node_id,
                    new_node_id=new_node.node_id,
                    node_class=key[3].value,
                    namespace=new_index.alias(key[0]),
                    namespace_uri=key[0],
                    confidence=confidence,
                    changes=_node_changes(old_node, new_node, old_index, new_index),
                    verdicts=(verdict("identifier_move"),),
                )
            )
    renumbered.sort(key=lambda entry: entry.label)
    return (
        renumbered,
        [node_identity for node_identity in gone if node_identity not in paired_removed],
        [node_identity for node_identity in fresh if node_identity not in paired_added],
    )

def _pair_renames(
    gone: list[Identity],
    fresh: list[Identity],
    old_index: ModelIndex,
    new_index: ModelIndex,
) -> tuple[list[RenumberedNode], set[Identity], set[Identity]]:
    """Pair a removed and an added node that differ only in their BrowseName (§2.1.2).

    A node that vanished and came back with the same identifier-free shape under another name
    is a rename, not an unrelated removal plus addition.  Only an unambiguous candidate is
    paired, and the entry says so, because pairing is a guess.
    """
    renamed: list[RenumberedNode] = []
    paired_removed: set[Identity] = set()
    paired_added: set[Identity] = set()
    candidates: dict[tuple[str, str, NodeClass], list[Identity]] = {}
    for node_identity in fresh:
        node = new_index.nodes[node_identity]
        candidates.setdefault(
            (node.node_id.namespace, node.node_id.server_uri or "", node.node_class), []
        ).append(node_identity)
    for node_identity in sorted(gone, key=_sort_key):
        old_node = old_index.nodes[node_identity]
        group = candidates.get(
            (old_node.node_id.namespace, old_node.node_id.server_uri or "", old_node.node_class),
            [],
        )
        matches = [
            candidate
            for candidate in group
            if candidate not in paired_added
            and _differs_only_in_name(old_node, new_index.nodes[candidate], old_index, new_index)
        ]
        if len(matches) != 1:
            continue
        new_node = new_index.nodes[matches[0]]
        paired_removed.add(node_identity)
        paired_added.add(matches[0])
        renamed.append(
            RenumberedNode(
                label=_label(new_node),
                old_node_id=old_node.node_id,
                new_node_id=new_node.node_id,
                node_class=new_node.node_class.value,
                namespace=new_index.alias(new_node.node_id.namespace),
                namespace_uri=new_node.node_id.namespace,
                confidence="heuristic",
                changes=[
                    Change(
                        area="node",
                        kind="renamed",
                        old=old_node.browse_name.name,
                        new=new_node.browse_name.name,
                        verdict=verdict("node_renamed"),
                    )
                ],
                verdicts=(verdict("identifier_move"),),
            )
        )
    renamed.sort(key=lambda entry: entry.label)
    return renamed, paired_removed, paired_added

def _differs_only_in_name(
    old_node: UANode, new_node: UANode, old: ModelIndex, new: ModelIndex
) -> bool:
    """Whether the two nodes are identical apart from their BrowseName."""
    differences = [change.kind for change in _node_changes(old_node, new_node, old, new)]
    return differences == ["browse_name"]

def _move_key(node: UANode) -> tuple[str, str, str, NodeClass]:
    """Pairing key of a renumbered node: namespace, server, BrowseName, node class.

    Server qualification belongs to the identity, so re-qualifying a node against another
    server is not a move — it reads as a removal plus an addition.
    """
    return (
        node.node_id.namespace,
        node.node_id.server_uri or "",
        node.browse_name.name,
        node.node_class,
    )

def _removal_verdicts(
    node: UANode, externalized: ExternalSet = frozenset()
) -> tuple[RuleVerdict, ...]:
    """The rule verdicts for a node that vanished from the model.

    Types, encodings and placeholders are part of the published contract; so is an
    explicitly ``Mandatory`` declaration.  Nodes of the OPC UA namespace are not this
    model's declarations, and an optional declaration carries no promise.  A node whose
    namespace the new document declares as a ``RequiredModel`` was externalized by the
    export (§11.2), not removed.  A removed ConformanceUnit or Profile additionally loses
    test scope (§12.1, §12.2), which is worth naming even where the removal itself is not
    what breaks a consumer.
    """
    if node.node_id.namespace in externalized:
        return (verdict("declaration_externalized"),)
    verdicts = [_removal_base_verdict(node)]
    conformance = _conformance_role(node)
    if conformance is not None:
        verdicts.append(verdict("cu_removed" if conformance == "cu" else "profile_removed"))
    return tuple(verdicts)

def _removal_base_verdict(node: UANode) -> RuleVerdict:
    """The contract verdict of a removal, before conformance context."""
    if node.node_class.is_type or node.role in {NodeRole.ENCODING, NodeRole.PLACEHOLDER}:
        return verdict("node_removed")
    if node.node_id.namespace == UA_NAMESPACE_URI:
        return verdict("node_removed_standard")
    if _is_explicitly_mandatory(node):
        return verdict("node_removed")
    return verdict("node_removed_optional")

