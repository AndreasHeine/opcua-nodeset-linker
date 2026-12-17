"""Reference changes and how their targets are labelled (§3.2.11-§3.2.14).


Part of the semantic diff engine; see :mod:`nodeset_linker.diff.engine` for the dispatcher.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping

from nodeset_linker.diff.changes.common import (
    _NO_MOVES,
    ARGUMENT_DESCRIPTION_REFERENCES,
    DEPRECATION_OBJECT_NAME,
    DEPRECATION_REFERENCES,
    HARD_REFERENCES,
    HIERARCHY_REFERENCES,
    SOFT_REFERENCES,
    _conformance_role,
    _is_explicitly_mandatory,
    _lookup,
    _resolve,
    _target_label,
)
from nodeset_linker.diff.identity import (
    identity_text,
    reference_name,
)
from nodeset_linker.diff.index import ModelIndex
from nodeset_linker.diff.model import (
    Change,
)
from nodeset_linker.diff.rules import RuleContext, verdict
from nodeset_linker.graph.engine import OWNERSHIP_REFERENCES
from nodeset_linker.models.node import (
    Reference,
    UANode,
)
from nodeset_linker.models.node_class import NodeClass


def _reference_changes(
    old_node: UANode,
    new_node: UANode,
    old: ModelIndex,
    new: ModelIndex,
    moved: Mapping[str, str] = _NO_MOVES,
) -> list[Change]:
    """Added and removed references, keyed by reference type, target identity and direction.

    The key is the *identifier* of the reference type, never its browse name: `HasEncoding`
    and `i=38` are one reference, and renaming the declaration is a finding on that declaration,
    not a removal plus an addition on every node that points at it.
    A reference serialized on the opposite endpoint describes the same relationship. When
    an explicit spelling disappears, check that endpoint before reporting a change. Explicit
    duplicates still count: two declarations reduced to one remain a finding.
    A target that only moved identifier is resolved through the paired move: the move is a
    finding on the node itself, and must not read here as a detached child (§3.2.16, §3.2.17).
    """
    back = {new_text: old_text for old_text, new_text in moved.items()}
    old_counts = Counter(_resolved_key(ref, moved) for ref in old_node.references)
    new_counts = Counter(_resolved_key(ref, moved) for ref in new_node.references)
    old_names = {_resolved_key(ref, moved): reference_name(ref) for ref in old_node.references}
    new_names = {_resolved_key(ref, moved): reference_name(ref) for ref in new_node.references}
    changes: list[Change] = []
    for key in sorted(set(old_counts) | set(new_counts)):
        type_identity, target, is_forward = key
        old_name = _reference_type_label(old, type_identity, old_names.get(key, ""))
        new_name = _reference_type_label(new, type_identity, new_names.get(key, ""))
        if new_name in HIERARCHY_REFERENCES or old_name in HIERARCHY_REFERENCES:
            continue
        old_count = old_counts.get(key, 0)
        new_count = new_counts.get(key, 0)
        # An inverse declaration on the other endpoint is the same logical edge, not a
        # removal/addition. Only fill an absent spelling; preserve explicit multiplicity.
        if old_count == 0 and _opposite_declared(old, old_node, key, moved, back):
            old_count = 1
        if new_count == 0 and _opposite_declared(new, new_node, key, moved, {}):
            new_count = 1
        # A move of the target's identifier is reported once, on the node that moved.
        if old_count > new_count:
            original = back.get(target, target)
            changes.append(
                Change(
                    area="reference",
                    kind="removed",
                    subject=_reference_subject(
                        old_name, old, original, is_forward, old_count, new_count
                    ),
                    old=old_name,
                    verdict=verdict(
                        "removed",
                        RuleContext(
                            reference=_reference_category(old_name, original, old, old_node)
                        ),
                    ),
                )
            )
        elif new_count > old_count:
            changes.append(
                Change(
                    area="reference",
                    kind="added",
                    subject=_reference_subject(
                        new_name, new, target, is_forward, old_count, new_count
                    ),
                    new=new_name,
                    verdict=verdict(
                        "added",
                        RuleContext(reference=_reference_category(new_name, target, new, new_node)),
                    ),
                )
            )
            version = (
                _deprecation_target_name(new, target)
                if new_name in DEPRECATION_REFERENCES
                else None
            )
            if version is not None:
                changes.append(
                    Change(
                        area="reference",
                        kind="deprecation_version",
                        subject="Deprecation version",
                        new=version,
                        verdict=verdict("deprecation_version"),
                    )
                )
    return changes


def _opposite_declared(
    index: ModelIndex,
    owner: UANode,
    key: tuple[str, str, bool],
    moved: Mapping[str, str],
    back: Mapping[str, str],
) -> bool:
    """Whether the other endpoint spells this same edge in the opposite direction."""
    type_identity, target, is_forward = key
    other = _lookup(index, back.get(target, target))
    if other is None:
        return False
    opposite = (type_identity, _resolve(identity_text(owner.node_id), moved), not is_forward)
    return any(_resolved_key(ref, moved) == opposite for ref in other.references)


def _reference_type_label(index: ModelIndex, type_identity: str, name: str) -> str:
    """The name a report shows for a reference type.

    A document may spell the type as an identifier without naming it; the declaration of that
    identifier supplies the name, so hierarchy and contract rules can still recognise it.
    """
    if name:
        return name
    if type_identity.startswith("name:"):
        return ""
    declaration = _lookup(index, type_identity)
    return declaration.browse_name.name if declaration is not None else ""

def _reference_subject(
    name: str, index: ModelIndex, target: str, is_forward: bool, old_count: int, new_count: int
) -> str:
    """`HasComponent -> Target`, with the multiplicity stated when a reference was duplicated."""
    subject = f"{name or 'Reference'} -> {_target_label(index, target, is_forward)}"
    if old_count > 1 or new_count > 1:
        subject += f" ({old_count} -> {new_count})"
    return subject

def _deprecation_target_name(index: ModelIndex, target: str) -> str | None:
    """The BrowseName of a deprecation object that names its version (§14.3.2)."""
    node = _lookup(index, target)
    if node is None or node.node_class is not NodeClass.OBJECT:
        return None
    return node.browse_name.name if DEPRECATION_OBJECT_NAME.search(node.browse_name.name) else None

def _reference_key(ref: Reference) -> tuple[str, str, bool]:
    """Identity key of a reference: reference type identity, target identity, direction.

    Two spellings of one reference type — `ReferenceType="HasEncoding"` and
    `ReferenceType="i=38"` — are the same reference, and a renamed reference type declaration is
    a change on that declaration, not one removal plus one addition on every node pointing at
    it; both need the identifier of the type, never its browse name.  A reference that names no
    identifier at all falls back to its name, so it still pairs with itself.
    """
    type_identity = (
        identity_text(ref.reference_type)
        if ref.reference_type is not None
        else f"name:{ref.type_name}"
    )
    return (type_identity, identity_text(ref.target), ref.is_forward)

def _resolved_key(ref: Reference, moved: Mapping[str, str]) -> tuple[str, str, bool]:
    type_identity, target, is_forward = _reference_key(ref)
    return (type_identity, _resolve(target, moved), is_forward)

def _reference_category(
    name: str, target: str, index: ModelIndex, owner: UANode | None = None
) -> str:
    """Which kind of reference this is, so the rule table can judge its removal.

    Contract references (subtype, type definition, interface, encoding, event) break a
    consumer; navigation references only change browsing; an ownership reference breaks
    when its target is an explicitly mandatory declaration; an argument description
    reference (§5) is documentation; an IsDeprecated reference is judged by the deprecation
    rules (§14.2).  Members of a ConformanceUnit or Profile are judged by the conformance
    rules (§12.1, §12.2), because they declare a test scope rather than a model contract.
    """
    if owner is not None and _conformance_role(owner) is not None:
        return "cu_dependency"
    if name in DEPRECATION_REFERENCES:
        return "deprecation"
    if name in ARGUMENT_DESCRIPTION_REFERENCES:
        # Documentation about an argument (§5), never a declaration the caller depends on.
        return "argument_metadata"
    if name in SOFT_REFERENCES:
        return "soft"
    if name in HARD_REFERENCES:
        return "hard"
    node = _lookup(index, target)
    if node is not None and name in OWNERSHIP_REFERENCES:
        return "mandatory_child" if _is_explicitly_mandatory(node) else "optional_child"
    return "other"

