"""Structure, Union and Enum definition members (§7.9, §10).


Part of the semantic diff engine; see :mod:`nodeset_linker.diff.engine` for the dispatcher.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import replace

from nodeset_linker.diff.changes.common import (
    _NO_MOVES,
    DefinitionMember,
    _joined,
    _same_target,
    _spell_value,
    _text,
)
from nodeset_linker.diff.index import ModelIndex
from nodeset_linker.diff.model import (
    Change,
)
from nodeset_linker.diff.rules import RuleContext, verdict
from nodeset_linker.models.identifiers import ExpandedNodeId
from nodeset_linker.models.node import (
    Definition,
    EnumValue,
    FieldMetadata,
    OptionSetValue,
    StructureField,
    UADataType,
    UANode,
    UnionAlternative,
)

FIELD_METADATA_LABELS: tuple[tuple[str, str], ...] = (
    ("symbolic_name", "SymbolicName"),
    ("value_rank", "ValueRank"),
    ("array_dimensions", "ArrayDimensions"),
    ("max_string_length", "MaxStringLength"),
    ("allow_sub_types", "AllowSubTypes"),
)

MEMBER_LABELS = {"display_name": "DisplayName", "description": "Description"}

def _definition_changes(
    old_node: UANode,
    new_node: UANode,
    old: ModelIndex,
    new: ModelIndex,
    moved: Mapping[str, str] = _NO_MOVES,
) -> list[Change]:
    """Diff the structured definition of a data type: Structure, Enum, Union, OptionSet."""
    if not isinstance(old_node, UADataType) or not isinstance(new_node, UADataType):
        return []
    old_definition: Definition | None = old_node.definition
    new_definition: Definition | None = new_node.definition
    if old_definition is None and new_definition is None:
        return []
    if old_definition is None or new_definition is None:
        return [
            Change(
                area="definition",
                kind="definition_kind",
                old=old_definition.kind if old_definition else None,
                new=new_definition.kind if new_definition else None,
                verdict=verdict("definition_kind"),
            )
        ]
    if old_definition.kind != new_definition.kind:
        return [
            Change(
                area="definition",
                kind="definition_kind",
                old=old_definition.kind,
                new=new_definition.kind,
                verdict=verdict("definition_kind"),
            )
        ]
    if new_definition.kind == "Structure":
        changes = _structure_changes(old_definition.fields, new_definition.fields, old, new, moved)
    elif new_definition.kind == "Union":
        changes = _union_changes(
            old_definition.union_alternatives,
            new_definition.union_alternatives,
            old,
            new,
            moved,
        )
    elif new_definition.kind == "Enum":
        changes = _value_member_changes(
            old_definition.enum_values, new_definition.enum_values, member="enum_value"
        )
    elif new_definition.kind == "OptionSet":
        changes = _value_member_changes(
            old_definition.option_set_values,
            new_definition.option_set_values,
            member="option_set_value",
        )
    else:
        changes = []
    duplicates = _duplicate_members(new_definition)
    if duplicates:
        # A name-keyed comparison cannot see two members of one name, so they are named here.
        changes.append(
            Change(
                area="definition",
                kind="duplicate_member",
                subject=new_definition.kind,
                new=", ".join(duplicates),
                verdict=verdict("duplicate_member"),
            )
        )
    return changes

def _duplicate_members(definition: Definition) -> tuple[str, ...]:
    """Member names the definition states more than once (§2.2, §2.3).

    The occurrences are counted before the name-keyed lookups are built: a dict would keep
    the last member of a name and hide the duplicate from every comparison.
    """
    groups: tuple[tuple[str, Sequence[str]], ...] = (
        ("field", [field.name for field in definition.fields]),
        ("enum value", [value.name for value in definition.enum_values]),
        ("OptionSet bit", [bit.name for bit in definition.option_set_values]),
        ("Union alternative", [alternative.name for alternative in definition.union_alternatives]),
    )
    found: list[str] = []
    for label, names in groups:
        for name, count in sorted(Counter(names).items()):
            if count > 1:
                found.append(f"{label} {name} ({count} occurrences)")
    return tuple(found)

def _structure_changes(
    old_fields: Sequence[StructureField],
    new_fields: Sequence[StructureField],
    old: ModelIndex,
    new: ModelIndex,
    moved: Mapping[str, str] = _NO_MOVES,
) -> list[Change]:
    old_by_name = {field.name: field for field in old_fields}
    new_by_name = {field.name: field for field in new_fields}
    changes: list[Change] = []
    field_context = RuleContext(member="field")
    renames = _rename_pairs(old_fields, new_fields)
    renamed = {name for pair in renames for name in pair[:2]}
    for old_name, new_name, confidence in renames:
        gone = old_by_name[old_name]
        fresh = new_by_name[new_name]
        rename_context = RuleContext(member="field", rename_confidence=confidence)
        changes.append(
            Change(
                area="definition",
                kind="renamed",
                subject=new_name,
                old=old_name,
                new=new_name,
                verdict=verdict("renamed", rename_context),
            )
        )
        changes.extend(_metadata_changes(new_name, gone.metadata, fresh.metadata))
        changes.extend(_member_text_changes(new_name, gone, fresh))
    for name in sorted(set(old_by_name) | set(new_by_name)):
        if name in renamed:
            continue
        old_field = old_by_name.get(name)
        new_field = new_by_name.get(name)
        if old_field is None and new_field is not None:
            changes.append(
                Change(
                    area="definition",
                    kind="added",
                    subject=name,
                    new=new.label(new_field.data_type),
                    verdict=verdict("added", field_context),
                )
            )
            continue
        if new_field is None and old_field is not None:
            changes.append(
                Change(
                    area="definition",
                    kind="removed",
                    subject=name,
                    old=old.label(old_field.data_type),
                    verdict=verdict("removed", field_context),
                )
            )
            continue
        if old_field is None or new_field is None:
            continue
        if not _same_target(old_field.data_type, new_field.data_type, moved):
            changes.append(
                Change(
                    area="definition",
                    kind="changed",
                    subject=name,
                    old=old.label(old_field.data_type),
                    new=new.label(new_field.data_type),
                    verdict=verdict("changed", field_context),
                )
            )
        if old_field.is_optional != new_field.is_optional:
            changes.append(
                Change(
                    area="definition",
                    kind="changed",
                    subject=f"{name} IsOptional",
                    old=str(old_field.is_optional),
                    new=str(new_field.is_optional),
                    verdict=verdict("changed", field_context),
                )
            )
        changes.extend(_metadata_changes(name, old_field.metadata, new_field.metadata))
        changes.extend(_member_text_changes(name, old_field, new_field))
    changes.extend(
        _order_change(
            [field.name for field in old_fields],
            [field.name for field in new_fields],
            kind="field_order",
        )
    )
    return changes

def _rename_pairs(
    old_fields: Sequence[StructureField], new_fields: Sequence[StructureField]
) -> tuple[tuple[str, str, str], ...]:
    """Fields that vanished and reappeared under a new name, plus how sure that pairing is.

    A rename is proven only when exactly one field was removed and exactly one was added and
    they encode the same DataType; anything else is a guess a reader has to check (§2.2), and
    a pair whose DataType differs is left as a real removal plus addition instead of folded
    into a rename that would hide the type change.
    """
    new_names = {field.name for field in new_fields}
    old_names = {field.name for field in old_fields}
    gone = [field for field in old_fields if field.name not in new_names]
    fresh = [field for field in new_fields if field.name not in old_names]
    if not gone or not fresh:
        return ()
    confidence = "exact" if len(gone) == len(fresh) == 1 else "heuristic"
    return tuple(
        (old_field.name, new_field.name, confidence)
        for old_field, new_field in zip(gone, fresh, strict=False)
        if old_field.data_type == new_field.data_type
    )

def _union_changes(
    old_alternatives: Sequence[UnionAlternative],
    new_alternatives: Sequence[UnionAlternative],
    old: ModelIndex,
    new: ModelIndex,
    moved: Mapping[str, str] = _NO_MOVES,
) -> list[Change]:
    old_by_name = {alternative.name: alternative for alternative in old_alternatives}
    new_by_name = {alternative.name: alternative for alternative in new_alternatives}
    changes: list[Change] = []
    alternative_context = RuleContext(member="union_alternative")
    for name in sorted(set(old_by_name) | set(new_by_name)):
        old_alternative = old_by_name.get(name)
        new_alternative = new_by_name.get(name)
        if old_alternative is None and new_alternative is not None:
            changes.append(
                Change(
                    area="definition",
                    kind="added",
                    subject=name,
                    new=new.label(new_alternative.data_type),
                    verdict=verdict("added", alternative_context),
                )
            )
            continue
        if new_alternative is None and old_alternative is not None:
            changes.append(
                Change(
                    area="definition",
                    kind="removed",
                    subject=name,
                    old=old.label(old_alternative.data_type),
                    verdict=verdict("removed", alternative_context),
                )
            )
            continue
        if old_alternative is None or new_alternative is None:
            continue
        if not _same_target(old_alternative.data_type, new_alternative.data_type, moved):
            changes.append(
                Change(
                    area="definition",
                    kind="changed",
                    subject=name,
                    old=old.label(old_alternative.data_type),
                    new=new.label(new_alternative.data_type),
                    verdict=verdict("changed", alternative_context),
                )
            )
        changes.extend(_metadata_changes(name, old_alternative.metadata, new_alternative.metadata))
        changes.extend(_member_text_changes(name, old_alternative, new_alternative))
    changes.extend(
        _order_change(
            [alternative.name for alternative in old_alternatives],
            [alternative.name for alternative in new_alternatives],
            kind="alternative_order",
        )
    )
    return changes

def _value_member_changes(
    old_values: Sequence[EnumValue | OptionSetValue],
    new_values: Sequence[EnumValue | OptionSetValue],
    *,
    member: str,
) -> list[Change]:
    """Enum and OptionSet values: identity is the value name, a changed number breaks clients."""
    old_by_name = {value.name: value for value in old_values}
    new_by_name = {value.name: value for value in new_values}
    changes: list[Change] = []
    context = RuleContext(member=member)
    for name in sorted(set(old_by_name) | set(new_by_name)):
        old_value = old_by_name.get(name)
        new_value = new_by_name.get(name)
        if old_value is None and new_value is not None:
            changes.append(
                Change(
                    area="definition",
                    kind="added",
                    subject=f"{name} = {new_value.value}",
                    verdict=verdict("added", context),
                )
            )
            continue
        if new_value is None and old_value is not None:
            changes.append(
                Change(
                    area="definition",
                    kind="removed",
                    subject=f"{name} = {old_value.value}",
                    old=f"= {old_value.value}",
                    verdict=verdict("removed", context),
                )
            )
            continue
        if old_value is None or new_value is None:
            continue
        if old_value.value != new_value.value:
            changes.append(
                Change(
                    area="definition",
                    kind="changed",
                    subject=name,
                    old=str(old_value.value),
                    new=str(new_value.value),
                    verdict=verdict("changed", context),
                )
            )
        changes.extend(_metadata_changes(name, old_value.metadata, new_value.metadata))
        changes.extend(_member_text_changes(name, old_value, new_value))
    return changes

def _member_text_changes(name: str, old_member: object, new_member: object) -> list[Change]:
    """DisplayName/Description of a definition member are documentation, never breaking."""
    changes: list[Change] = []
    for attribute, kind in (("display_name", "display_name"), ("description", "description")):
        old_text = _text(getattr(old_member, attribute, None))
        new_text = _text(getattr(new_member, attribute, None))
        if old_text != new_text:
            changes.append(
                Change(
                    area="definition",
                    kind="changed",
                    subject=f"{name} {MEMBER_LABELS[kind]}",
                    old=old_text,
                    new=new_text,
                    verdict=verdict("changed", RuleContext(member="member_text")),
                )
            )
    return changes

def _metadata_changes(name: str, old_meta: FieldMetadata, new_meta: FieldMetadata) -> list[Change]:
    """ValueRank, ArrayDimensions, MaxStringLength, AllowSubTypes: all part of the contract.

    Two of them are judged by their direction: a smaller limit or a switched-off
    AllowSubTypes rejects values a consumer already sent, while the other direction only
    widens the model (§3.2.5).
    """
    changes: list[Change] = []
    for attribute, label in FIELD_METADATA_LABELS:
        old_value = getattr(old_meta, attribute)
        new_value = getattr(new_meta, attribute)
        if old_value == new_value:
            continue
        context = RuleContext(member="member_metadata", metadata_attribute=attribute)
        if attribute == "max_string_length":
            context = replace(context, tightened=_limit_tightened(old_value, new_value))
        elif attribute == "allow_sub_types":
            context = replace(context, tightened=bool(old_value) and not bool(new_value))
        changes.append(
            Change(
                area="definition",
                kind="changed",
                subject=f"{name} {label}",
                old=_spell_value(old_value),
                new=_spell_value(new_value),
                verdict=verdict("changed", context),
            )
        )
    return changes

def _limit_tightened(old_value: int | None, new_value: int | None) -> bool:
    """Whether a MaxStringLength change rejects values that were valid before (§3.2.5)."""
    old_limit = old_value if old_value else None
    new_limit = new_value if new_value else None
    if new_limit is None:
        return False
    return old_limit is None or new_limit < old_limit

def _order_change(
    old_names: Sequence[str], new_names: Sequence[str], *, kind: str
) -> list[Change]:
    """A Structure or Union re-ordered its members, which changes the encoding."""
    common = set(old_names) & set(new_names)
    old_order = [name for name in old_names if name in common]
    new_order = [name for name in new_names if name in common]
    if old_order == new_order:
        return []
    return [
        Change(
            area="definition",
            kind=kind,
            old=", ".join(old_order),
            new=", ".join(new_order),
            verdict=verdict(kind),
        )
    ]

def _members(definition: Definition) -> tuple[DefinitionMember, ...]:
    """The members of a definition, whatever kind it carries."""
    if definition.kind == "Enum":
        return tuple(definition.enum_values)
    if definition.kind == "OptionSet":
        return tuple(definition.option_set_values)
    if definition.kind == "Union":
        return tuple(definition.union_alternatives)
    return tuple(definition.fields)

def _field_contract(
    structure_field: StructureField,
) -> tuple[ExpandedNodeId | None, int | None, tuple[str, ...]]:
    """What a field promises: its DataType plus the array contract (§3.2.10)."""
    metadata = structure_field.metadata
    return (structure_field.data_type, metadata.value_rank, metadata.array_dimensions)

def _spell_field(structure_field: StructureField, index: ModelIndex) -> str:
    """A field contract spelled out, so a report says what the subtype expected."""
    parts = [index.label(structure_field.data_type)]
    if structure_field.metadata.value_rank is not None:
        parts.append(f"ValueRank {structure_field.metadata.value_rank}")
    if structure_field.metadata.array_dimensions:
        parts.append(f"ArrayDimensions {_joined(structure_field.metadata.array_dimensions)}")
    return ", ".join(parts)

def _enum_clashes(supertype: UADataType, subtype: UADataType) -> list[str]:
    """Numeric values that make a supertype impossible to create over its subtypes (§3.2.10)."""
    supertype_definition = supertype.definition
    subtype_definition = subtype.definition
    if supertype_definition is None or subtype_definition is None:
        return []
    if supertype_definition.kind != "Enum" or subtype_definition.kind != "Enum":
        return []
    numbers = {value.name: value.value for value in supertype_definition.enum_values}
    return [
        f"{value.name}: supertype {numbers[value.name]}, subtype {value.value}"
        for value in subtype_definition.enum_values
        if value.name in numbers and numbers[value.name] != value.value
    ]

