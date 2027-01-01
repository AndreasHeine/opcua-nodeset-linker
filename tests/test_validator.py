"""Semantic validation tests."""

from __future__ import annotations

from dataclasses import replace

import pytest
from tests.conftest import (
    DATA,
    UA_NS,
    make_data_type,
    make_method,
    make_object,
    make_object_type,
    make_reference_type,
    make_variable,
    node_id,
)

from nodeset_linker.models.identifiers import ExpandedNodeId, NodeId, QualifiedName
from nodeset_linker.models.namespace import ModelInfo, Namespace, RolePermission
from nodeset_linker.models.node import (
    Definition,
    EnumValue,
    FieldMetadata,
    LocalizedText,
    OptionSetValue,
    Reference,
    StructureField,
    UADataType,
    UANode,
    UAReferenceType,
    UAVariable,
    UAVariableType,
    UnionAlternative,
)
from nodeset_linker.models.node_class import ModellingRule, NodeClass, NodeRole
from nodeset_linker.repository.model import build_model
from nodeset_linker.utils.errors import ValidationError
from nodeset_linker.validator.semantic import (
    Finding,
    SemanticValidator,
    ValidationReport,
    ValidationState,
    validate_model,
)


def ref(name: str, target: int) -> tuple[Reference, ...]:
    reference_type_id = {
        "HasSubtype": 45,
        "HasEncoding": 38,
        "HasTypeDefinition": 40,
        "HasComponent": 47,
        "HasProperty": 46,
        "HasModellingRule": 37,
    }.get(name, 0)
    return (
        Reference(
            reference_type=node_id(reference_type_id, UA_NS), type_name=name,
            target=node_id(target),
            is_forward=name != "HasSubtype",
        ),
    )


def std_ref(number: int, target: ExpandedNodeId, *, is_forward: bool = True) -> Reference:
    """A reference keyed by a standard ReferenceType identifier.

    The Part 3 §7 source/target matrix keys on the resolved namespace-zero
    identifier, unlike :func:`ref`, which only maps six browse names (everything
    else would default to i=0).
    """
    return Reference(reference_type=node_id(number), target=target, is_forward=is_forward)


def make_view(browse: str, number: int, refs: tuple[Reference, ...] = ()) -> UANode:
    return replace(make_object(browse, number, refs), node_class=NodeClass.VIEW)


def typedef_ref(target: ExpandedNodeId) -> Reference:
    """A named HasTypeDefinition reference; ``UANode.type_definition`` is name-based."""
    return Reference(
        target=target, reference_type=node_id(40), type_name="HasTypeDefinition"
    )


def notifier_object(browse: str, number: int, refs: tuple[Reference, ...] = ()) -> UANode:
    """An Object with the SubscribeToEvents bit set (§7.17 event sources)."""
    return replace(
        make_object(browse, number, refs), attributes={"EventNotifier": "1"}
    )


#: A namespace outside zero, for vendor ReferenceType declarations.
VENDOR_NS = "http://example.org/vendor/"


def vendor_reference_type(
    browse: str, number: int, refs: tuple[Reference, ...] = ()
) -> UAReferenceType:
    """A ReferenceType declared in a vendor namespace — not namespace zero."""
    return replace(
        make_reference_type(browse, number, refs),
        node_id=node_id(number, VENDOR_NS),
    )


def test_validation_report_exposes_four_outcomes() -> None:
    report = ValidationReport()
    assert report.state is ValidationState.PASS
    report.warnings.append(Finding("NOTICE", "review required"))
    assert report.state is ValidationState.WARNING
    report.indeterminate.append(Finding("UNKNOWN", "evidence missing"))
    assert report.state is ValidationState.INDETERMINATE
    report.errors.append(Finding("INVALID", "requirement violated"))
    assert report.state is ValidationState.FAIL


class TestValidation:
    def test_clean_model_passes(self) -> None:
        model = build_model([make_object_type("BaseObjectType", 58)])
        report = validate_model(model)
        assert report.ok
        assert report.errors == []

    def test_missing_reference_target_is_an_error(self) -> None:
        model = build_model([make_object("A", 1, refs=ref("HasComponent", 999))])
        report = validate_model(model)
        assert not report.ok
        assert any(f.code == "REF_TARGET_MISSING" for f in report.errors)

    def test_hasproperty_targets_variables_and_properties_cannot_source_hierarchical_refs(
        self,
    ) -> None:
        wrong_target = make_object(
            "Owner", 1, refs=ref("HasProperty", 2)
        )
        report = validate_model(build_model([wrong_target, make_object("NotVariable", 2)]))
        assert any(f.code == "HASPROPERTY_TARGET_CLASS_MISMATCH" for f in report.errors)

        owner = make_object("Owner", 10, refs=ref("HasProperty", 11))
        property_node = make_variable(
            "Property",
            11,
            refs=(
                Reference(target=node_id(10), type_name="HasProperty", is_forward=False),
                Reference(target=node_id(12), type_name="HasComponent"),
            ),
        )
        child = make_object("Child", 12)
        report = validate_model(build_model([owner, property_node, child]))
        assert any(
            finding.code == "PROPERTY_HIERARCHICAL_SOURCE_FORBIDDEN"
            for finding in report.errors
        )

    def test_reference_type_identifier_must_resolve_to_reference_type(self) -> None:
        namespace = "http://example.org/References/"
        source = make_object("Source", 1)
        source = replace(
            source,
            references=(
                Reference(
                    target=ExpandedNodeId(NodeId.numeric_id(3), namespace),
                    reference_type=ExpandedNodeId(NodeId.numeric_id(2), namespace),
                    type_name="HasCustomReference",
                ),
            ),
        )
        wrong_class = replace(
            make_object("NotReferenceType", 2),
            node_id=ExpandedNodeId(NodeId.numeric_id(2), namespace),
            browse_name=QualifiedName(name="NotReferenceType", namespace_uri=namespace),
        )
        target = replace(
            make_object("Target", 3),
            node_id=ExpandedNodeId(NodeId.numeric_id(3), namespace),
            browse_name=QualifiedName(name="Target", namespace_uri=namespace),
        )
        report = validate_model(build_model([source, wrong_class, target]))
        assert any(f.code == "REFERENCE_TYPE_CLASS_MISMATCH" for f in report.errors)

    def test_missing_node_role_permission_target_is_an_error(self) -> None:
        node = replace(
            make_object("A", 1), role_permissions=(RolePermission(node_id(999), 1),)
        )
        report = validate_model(build_model([node]))
        assert any(f.code == "ROLE_PERMISSION_TARGET_MISSING" for f in report.errors)

    def test_missing_model_role_permission_target_is_an_error(self) -> None:
        namespace = UA_NS
        model = build_model([make_object("A", 1)])
        model.models[namespace] = ModelInfo(
            namespace_uri=namespace,
            role_permissions=(RolePermission(node_id(999), 1),),
        )

        report = validate_model(model)

        assert any(
            finding.code == "MODEL_ROLE_PERMISSION_TARGET_MISSING" for finding in report.errors
        )

    def test_variable_requires_exactly_one_type_definition(self) -> None:
        missing = make_variable("Missing", 1)
        report = validate_model(build_model([missing]))
        assert any(f.code == "VARIABLE_TYPE_DEFINITION_MISSING" for f in report.errors)

        one = make_variable("One", 1, refs=ref("HasTypeDefinition", 2))
        extra = make_variable("Extra", 3, refs=ref("HasTypeDefinition", 2) + ref("HasTypeDefinition", 4))
        report = validate_model(build_model([one, extra, make_object_type("Type", 2), make_object_type("Other", 4)]))
        assert any(f.code == "VARIABLE_TYPE_DEFINITION_MULTIPLE" for f in report.errors)

    def test_object_requires_exactly_one_object_type_definition(self) -> None:
        missing = make_object("Missing", 1)
        report = validate_model(build_model([missing]))
        assert any(f.code == "OBJECT_TYPE_DEFINITION_MISSING" for f in report.errors)

        valid = make_object("Valid", 2, refs=ref("HasTypeDefinition", 3))
        object_type = make_object_type("Type", 3)
        report = validate_model(build_model([valid, object_type]))
        assert not any(f.code == "OBJECT_TYPE_DEFINITION_MISSING" for f in report.errors)
        assert not any(f.code == "TYPEDEF_CLASS_MISMATCH" for f in report.errors)

        multiple = make_object(
            "Multiple", 4,
            refs=ref("HasTypeDefinition", 3) + ref("HasTypeDefinition", 5),
        )
        report = validate_model(build_model([multiple, object_type, make_object_type("Other", 5)]))
        assert any(f.code == "OBJECT_TYPE_DEFINITION_MULTIPLE" for f in report.errors)

        wrong_class = make_object("WrongClass", 6, refs=ref("HasTypeDefinition", 7))
        variable_type = UAVariableType(
            node_id=node_id(7), browse_name=QualifiedName(name="VariableType")
        )
        report = validate_model(build_model([wrong_class, variable_type]))
        assert any(f.code == "TYPEDEF_CLASS_MISMATCH" for f in report.errors)

        abstract_type = replace(object_type, attributes={"IsAbstract": "true"})
        instance = make_object("Instance", 8, refs=ref("HasTypeDefinition", 3))
        report = validate_model(build_model([instance, abstract_type]))
        assert any(f.code == "TYPEDEF_ABSTRACT_INSTANTIATION" for f in report.errors)

        declaration = make_object_type("DeclarationOwner", 9, refs=ref("HasComponent", 8))
        report = validate_model(build_model([instance, abstract_type, declaration]))
        assert not any(f.code == "TYPEDEF_ABSTRACT_INSTANTIATION" for f in report.errors)

    def test_method_cannot_use_has_type_definition(self) -> None:
        method = replace(
            make_method("Run", 1),
            references=ref("HasTypeDefinition", 2),
        )
        report = validate_model(build_model([method, make_object_type("Type", 2)]))
        assert any(f.code == "METHOD_TYPE_DEFINITION_FORBIDDEN" for f in report.errors)

    def test_type_nodes_cannot_use_has_type_definition(self) -> None:
        object_type = make_object_type("BadType", 55, refs=ref("HasTypeDefinition", 58))
        report = validate_model(
            build_model([object_type, make_object_type("BaseObjectType", 58)])
        )
        assert any(f.code == "TYPEDEF_ON_TYPE_NODE_FORBIDDEN" for f in report.errors)

        data_type = make_data_type("BadDataType", 200, refs=ref("HasTypeDefinition", 24))
        data_report = validate_model(
            build_model([data_type, make_data_type("BaseDataType", 24)])
        )
        assert any(f.code == "TYPEDEF_ON_TYPE_NODE_FORBIDDEN" for f in data_report.errors)

        reference_type = make_reference_type(
            "BadReferenceType", 30, refs=ref("HasTypeDefinition", 31)
        )
        ref_report = validate_model(build_model([reference_type]))
        assert any(f.code == "TYPEDEF_ON_TYPE_NODE_FORBIDDEN" for f in ref_report.errors)

        # HasSubtype remains the valid specialization for type nodes.
        subtype = make_object_type("GoodType", 56, refs=ref("HasSubtype", 58))
        subtype_report = validate_model(
            build_model([subtype, make_object_type("BaseObjectType", 58)])
        )
        assert not any(
            f.code == "TYPEDEF_ON_TYPE_NODE_FORBIDDEN" for f in subtype_report.errors
        )

    def test_retained_modelling_rule_reference_must_target_a_standard_rule_object(self) -> None:
        reference = Reference(target=node_id(80), type_name="HasModellingRule")
        valid = build_model([make_object("Subject", 1, refs=(reference,)), make_object("Optional", 80)])
        report = validate_model(valid)
        assert not any(
            finding.code == "MODELLING_RULE_TARGET_CLASS_MISMATCH" for finding in report.errors
        )

        exposes_its_array = Reference(
            target=node_id(83), type_name="HasModellingRule"
        )
        exposes_report = validate_model(
            build_model(
                [
                    make_object("Subject", 1, refs=(exposes_its_array,)),
                    make_object("ExposesItsArray", 83),
                ]
            )
        )
        assert not any(
            finding.code == "MODELLING_RULE_TARGET_CLASS_MISMATCH"
            for finding in exposes_report.errors
        )

        vendor_uri = "urn:example:modelling-rules"
        custom_rule_id = ExpandedNodeId(NodeId.numeric_id(1), vendor_uri)
        custom_rule = replace(
            make_object(
                "VendorRule",
                1,
                refs=(ref("HasTypeDefinition", 77)),
            ),
            node_id=custom_rule_id,
            browse_name=QualifiedName(name="VendorRule", namespace_uri=vendor_uri),
        )
        custom_subject = replace(
            make_object("Subject", 2),
            references=(Reference(target=custom_rule_id, type_name="HasModellingRule"),),
        )
        report = validate_model(
            build_model([custom_subject, custom_rule, make_object_type("ModellingRuleType", 77)])
        )
        assert not any(
            finding.code in {
                "MODELLING_RULE_TARGET_CLASS_MISMATCH",
                "MODELLING_RULE_TARGET_TYPE_MISMATCH",
            }
            for finding in report.errors
        )

        wrong_class = build_model(
            [make_object("Subject", 1, refs=(reference,)), make_variable("Optional", 80)]
        )
        report = validate_model(wrong_class)
        assert any(
            finding.code == "MODELLING_RULE_TARGET_CLASS_MISMATCH" for finding in report.errors
        )

    def test_modelling_rule_subtype_overrides_only_tighten_constraints(self) -> None:
        base_type = make_object_type(
            "BaseType", 100, refs=ref("HasComponent", 101)
        )
        derived_type = make_object_type(
            "DerivedType",
            102,
            refs=ref("HasSubtype", 100) + ref("HasComponent", 103),
        )
        base_declaration = make_variable("Value", 101, rule=ModellingRule.MANDATORY)
        loosened = make_variable("Value", 103, rule=ModellingRule.OPTIONAL)
        report = validate_model(
            build_model([base_type, derived_type, base_declaration, loosened])
        )
        assert any(
            finding.code == "MODELLING_RULE_OVERRIDE_INVALID" for finding in report.errors
        )

        tightened = replace(loosened, modelling_rule=ModellingRule.MANDATORY)
        report = validate_model(
            build_model([base_type, derived_type, base_declaration, tightened])
        )
        assert not any(
            finding.code == "MODELLING_RULE_OVERRIDE_INVALID" for finding in report.errors
        )

        optional_base = replace(base_declaration, modelling_rule=ModellingRule.OPTIONAL)
        report = validate_model(
            build_model([base_type, derived_type, optional_base, loosened])
        )
        assert not any(
            finding.code == "MODELLING_RULE_OVERRIDE_INVALID" for finding in report.errors
        )

    def test_reference_type_requires_exactly_one_supertype(self) -> None:
        custom = make_reference_type("Custom", 30)
        report = validate_model(build_model([custom]))
        assert any(f.code == "REFTYPE_SUPERTYPE_MISSING" for f in report.errors)

        one = make_reference_type("One", 30, refs=ref("HasSubtype", 31))
        base = make_reference_type("References", 31)
        report = validate_model(build_model([one, base]))
        assert not any(f.code == "REFTYPE_SUPERTYPE_MISSING" for f in report.errors)

        spoofed_root = make_reference_type("References", 36)
        report = validate_model(build_model([spoofed_root]))
        assert any(f.code == "REFTYPE_SUPERTYPE_MISSING" for f in report.errors)

        invalid_root = make_reference_type("References", 31, refs=ref("HasSubtype", 32))
        report = validate_model(build_model([invalid_root, make_reference_type("Child", 32)]))
        assert any(f.code == "REFTYPE_ROOT_HAS_SUPERTYPE" for f in report.errors)

        duplicate_base = make_reference_type(
            "DuplicateBase", 84, refs=(*ref("HasSubtype", 31), *ref("HasSubtype", 31))
        )
        report = validate_model(build_model([duplicate_base]))
        assert any(f.code == "REFTYPE_SUPERTYPE_MULTIPLE" for f in report.errors)

    def test_reference_type_only_sources_subtype_and_property_references(self) -> None:
        invalid = make_reference_type("Custom", 60, refs=ref("HasComponent", 61))
        report = validate_model(build_model([invalid, make_object("Target", 61)]))
        assert any(f.code == "REFTYPE_SOURCE_REFERENCE_FORBIDDEN" for f in report.errors)

        valid = make_reference_type("Custom", 62, refs=ref("HasProperty", 63))
        property_node = make_variable("Property", 63)
        report = validate_model(build_model([valid, property_node]))
        assert not any(f.code == "REFTYPE_SOURCE_REFERENCE_FORBIDDEN" for f in report.errors)

    def test_reference_type_symmetry_and_inverse_name_are_consistent(self) -> None:
        symmetric_with_inverse = replace(
            make_reference_type("Symmetric", 70),
            attributes={"Symmetric": "true"},
            inverse_name="Inverse",
        )
        non_symmetric_without_inverse = replace(
            make_reference_type("NonSymmetric", 71),
            attributes={"Symmetric": "false"},
            inverse_name=None,
        )
        parent = replace(
            make_reference_type("Parent", 72, refs=ref("HasSubtype", 31)),
            attributes={"Symmetric": "false"},
            inverse_name="Parent inverse",
        )
        changed = replace(
            make_reference_type("Changed", 73, refs=ref("HasSubtype", 72)),
            attributes={"Symmetric": "true"},
            inverse_name=None,
        )
        report = validate_model(
            build_model(
                [
                    symmetric_with_inverse,
                    non_symmetric_without_inverse,
                    parent,
                    changed,
                    replace(
                        make_reference_type("UnknownSymmetry", 74),
                        attributes={},
                        inverse_name=None,
                    ),
                ]
            )
        )
        codes_found = {finding.code for finding in report.errors}
        assert "REFTYPE_SYMMETRIC_INVERSE_NAME_FORBIDDEN" in codes_found
        assert "REFTYPE_INVERSE_NAME_MISSING" in codes_found
        assert "REFTYPE_SYMMETRY_CHANGED" in codes_found

        abstract_parent = replace(
            make_reference_type("AbstractParent", 75, refs=ref("HasSubtype", 31)),
            attributes={"Symmetric": "true", "IsAbstract": "true"},
            inverse_name=None,
        )
        concrete_child = replace(
            make_reference_type("ConcreteChild", 76, refs=ref("HasSubtype", 75)),
            attributes={"Symmetric": "false"},
        )
        abstract_report = validate_model(build_model([abstract_parent, concrete_child]))
        assert not any(
            finding.code == "REFTYPE_SYMMETRY_CHANGED"
            for finding in abstract_report.errors
        )
        assert "REFTYPE_INVERSE_NAME_MISSING" in codes_found

    def test_reference_type_browse_names_are_unique(self) -> None:
        duplicate_a = make_reference_type("Duplicate", 80)
        duplicate_b = make_reference_type("Duplicate", 81)
        other_namespace = replace(
            make_reference_type("Duplicate", 82),
            node_id=ExpandedNodeId.parse("nsu=urn:other;i=82"),
            browse_name=QualifiedName(name="Duplicate", namespace_uri="urn:other"),
        )
        report = validate_model(build_model([duplicate_a, duplicate_b, other_namespace]))
        duplicate_findings = [
            finding for finding in report.errors if finding.code == "REFTYPE_BROWSENAME_DUPLICATE"
        ]
        assert len(duplicate_findings) == 2

    def test_event_source_references_require_subscribe_to_events(self) -> None:
        event_source = Reference(
            target=node_id(3),
            reference_type=node_id(48),
            type_name="HasNotifier",
        )
        invalid = replace(
            make_object(
                "Notifier", 1, refs=(*ref("HasTypeDefinition", 58), event_source)
            ),
            attributes={"EventNotifier": "0"},
        )
        report = validate_model(build_model([invalid, make_object("Target", 3)]))
        assert any(f.code == "OBJECT_EVENT_NOTIFIER_REQUIRED" for f in report.errors)

        valid = replace(invalid, attributes={"EventNotifier": "1"})
        report = validate_model(build_model([valid, make_object("Target", 3)]))
        assert not any(f.code == "OBJECT_EVENT_NOTIFIER_REQUIRED" for f in report.errors)

        unavailable = replace(invalid, attributes={})
        report = validate_model(build_model([unavailable, make_object("Target", 3)]))
        assert any(f.code == "OBJECT_EVENT_NOTIFIER_REQUIRED" for f in report.errors)

    def test_single_inheritance_for_object_variable_and_data_types(self) -> None:
        object_type = make_object_type(
            "ObjectChild", 40, refs=ref("HasSubtype", 41) + ref("HasSubtype", 42)
        )
        object_bases = [make_object_type("ObjectBaseA", 41), make_object_type("ObjectBaseB", 42)]
        variable_type = replace(
            UAVariableType(node_id=node_id(43), browse_name=QualifiedName(name="VariableChild")),
            references=ref("HasSubtype", 44) + ref("HasSubtype", 45),
        )
        variable_bases = [
            UAVariableType(node_id=node_id(number), browse_name=QualifiedName(name=f"VariableBase{number}"))
            for number in (44, 45)
        ]
        data_type = make_data_type(
            "DataChild", 46, refs=ref("HasSubtype", 47) + ref("HasSubtype", 48)
        )
        data_bases = [make_data_type("DataBaseA", 47), make_data_type("DataBaseB", 48)]
        report = validate_model(
            build_model([object_type, *object_bases, variable_type, *variable_bases, data_type, *data_bases])
        )
        assert sum(f.code == "SUBTYPE_SUPERTYPE_MULTIPLE" for f in report.errors) == 3

        duplicate_object_base = make_object_type(
            "DuplicateObjectBase", 52,
            refs=(*ref("HasSubtype", 58), *ref("HasSubtype", 58)),
        )
        duplicate = validate_model(build_model([duplicate_object_base]))
        assert any(f.code == "SUBTYPE_SUPERTYPE_MULTIPLE" for f in duplicate.errors)

        missing = validate_model(
            build_model(
                [
                    make_object_type("MissingObjectBase", 49),
                    UAVariableType(
                        node_id=node_id(50), browse_name=QualifiedName(name="MissingVariableBase")
                    ),
                    make_data_type("MissingDataBase", 51),
                ]
            )
        )
        assert sum(f.code == "SUBTYPE_SUPERTYPE_MISSING" for f in missing.errors) == 3

        roots = validate_model(
            build_model(
                [
                    make_object_type("BaseObjectType", 58),
                    UAVariableType(
                        node_id=node_id(62), browse_name=QualifiedName(name="BaseVariableType")
                    ),
                    make_data_type("BaseDataType", 24),
                ]
            )
        )
        assert not any(f.code == "SUBTYPE_SUPERTYPE_MISSING" for f in roots.errors)

        invalid_roots = validate_model(
            build_model(
                [
                    make_object_type("BaseObjectType", 58, refs=ref("HasSubtype", 59)),
                    UAVariableType(
                        node_id=node_id(62),
                        browse_name=QualifiedName(name="BaseVariableType"),
                        references=ref("HasSubtype", 63),
                    ),
                    make_data_type("BaseDataType", 24, refs=ref("HasSubtype", 25)),
                    make_object_type("ChildObjectType", 59),
                    UAVariableType(node_id=node_id(63), browse_name=QualifiedName(name="ChildVariableType")),
                    make_data_type("ChildDataType", 25),
                ]
            )
        )
        assert sum(
            f.code == "TYPE_HIERARCHY_ROOT_HAS_SUPERTYPE" for f in invalid_roots.errors
        ) == 3

    def test_symbolic_name_lexical_errors_and_clean_control(self) -> None:
        good = replace(make_variable("Good", 91), symbolic_name="Good_2")
        bad = replace(make_variable("Bad", 92), symbolic_name="1starts-with-digit")
        report = validate_model(build_model([good, bad]))
        flagged = {
            finding.node_id
            for finding in report.errors
            if finding.code == "SYMBOLIC_NAME_LEXICAL_INVALID"
        }
        assert bad.node_id in flagged
        assert good.node_id not in flagged

    def test_definition_and_field_symbolic_names_use_the_same_lexeme(self) -> None:
        from nodeset_linker.models.node import FieldMetadata, StructureField

        bad_def = make_data_type(
            "BadDef",
            98,
            definition=Definition(
                kind="Structure",
                name="BadDef",
                symbolic_name="1bad-definition",
                fields=(
                    StructureField(
                        name="ok",
                        data_type=node_id(24),
                        metadata=FieldMetadata(symbolic_name="ok_field"),
                    ),
                    StructureField(
                        name="bad",
                        data_type=node_id(24),
                        metadata=FieldMetadata(symbolic_name="9bad-field"),
                    ),
                ),
            ),
        )
        report = validate_model(build_model([bad_def]))
        messages = [
            f.message
            for f in report.errors
            if f.code == "SYMBOLIC_NAME_LEXICAL_INVALID"
        ]
        # Both the Definition-level and the offending field-level name are flagged;
        # the well-formed field name is not.
        assert any("Definition" in m and "1bad-definition" in m for m in messages)
        assert any("Field 'bad'" in m and "9bad-field" in m for m in messages)
        assert not any("ok_field" in m for m in messages)

    def test_duplicate_locale_in_display_name_is_an_error(self) -> None:
        dup = replace(
            make_object("DupLocale", 94),
            display_names=(
                LocalizedText("DupLocale", "en-US"),
                LocalizedText("DupLocale again", "en-US"),
            ),
        )
        report = validate_model(build_model([dup]))
        assert any(
            finding.code == "LOCALIZED_TEXT_LOCALE_DUPLICATE" for finding in report.errors
        )

        # Distinct locales are the documented multi-language form and stay clean.
        other = replace(
            make_object("OtherLocale", 95),
            display_names=(
                LocalizedText("OtherLocale", "en-US"),
                LocalizedText("OtherLocale", "de-DE"),
            ),
        )
        report = validate_model(build_model([other]))
        assert not any(
            finding.code == "LOCALIZED_TEXT_LOCALE_DUPLICATE" for finding in report.errors
        )

    def test_release_status_on_instance_declaration_is_edition_scoped(self) -> None:
        decl = replace(
            make_variable("Decl", 96),
            modelling_rule=ModellingRule.OPTIONAL,
            attributes={"ReleaseStatus": "Deprecated"},
        )
        # Compatibility edition (no target stated): the official 1.04 corpus still
        # ships this form, so it stays indeterminate instead of becoming an error.
        compat = validate_model(build_model([decl]))
        assert any(
            finding.code == "RELEASE_STATUS_ON_INSTANCE_DECLARATION"
            for finding in compat.indeterminate
        )
        assert not any(
            finding.code == "RELEASE_STATUS_ON_INSTANCE_DECLARATION"
            for finding in compat.errors
        )

        # Strict edition: the pinned OPC 10000-6 prohibition becomes an error.
        strict = validate_model(build_model([decl]), model_version_required=True)
        assert any(
            finding.code == "RELEASE_STATUS_ON_INSTANCE_DECLARATION"
            for finding in strict.errors
        )

        # A rule-carrying instance without the field, and a rule-less instance
        # with the field (not an InstanceDeclaration), are both clean.
        clean = replace(
            make_variable("Clean", 97),
            attributes={"ReleaseStatus": "Deprecated"},
        )
        report = validate_model(build_model([clean]))
        assert not any(
            finding.code == "RELEASE_STATUS_ON_INSTANCE_DECLARATION"
            for finding in report.errors + report.indeterminate
        )

    def test_subtype_references_never_involve_instances(self) -> None:
        object_type = make_object_type("SpecializedType", 51)

        # The subtype-side declaration: an instance cannot have a supertype.
        instance = make_object("Instance", 52, refs=ref("HasSubtype", 51))
        report = validate_model(build_model([object_type, instance]))
        assert any(f.code == "SUBTYPE_INSTANCE_FORBIDDEN" for f in report.errors)

        # The base-side declaration direction is judged as well.
        forward_declaring = make_object(
            "ForwardSource",
            53,
            refs=(Reference(target=node_id(51), type_name="HasSubtype", is_forward=True),),
        )
        forward_report = validate_model(build_model([object_type, forward_declaring]))
        assert any(f.code == "SUBTYPE_INSTANCE_FORBIDDEN" for f in forward_report.errors)

        # One logical edge declared from both sides is reported once.
        mirrored = validate_model(
            build_model(
                [
                    make_object("InstanceA", 54, refs=ref("HasSubtype", 55)),
                    make_object(
                        "InstanceB",
                        55,
                        refs=(
                            Reference(
                                target=node_id(54), type_name="HasSubtype", is_forward=True
                            ),
                        ),
                    ),
                ]
            )
        )
        assert sum(f.code == "SUBTYPE_INSTANCE_FORBIDDEN" for f in mirrored.errors) == 1

        # Instances are typed through HasTypeDefinition, which stays valid.
        typed = make_object("Typed", 56, refs=ref("HasTypeDefinition", 51))
        typed_report = validate_model(build_model([object_type, typed]))
        assert not any(f.code == "SUBTYPE_INSTANCE_FORBIDDEN" for f in typed_report.errors)

    def test_type_abstractness_requires_boolean_evidence(self) -> None:
        missing = validate_model(build_model([make_object_type("MissingFlag", 90)]))
        assert not any(f.code == "TYPE_ABSTRACTNESS_INVALID" for f in missing.errors)

        invalid_type = replace(
            make_object_type("InvalidFlag", 91), attributes={"IsAbstract": "sometimes"}
        )
        invalid = validate_model(build_model([invalid_type]))
        assert any(f.code == "TYPE_ABSTRACTNESS_INVALID" for f in invalid.errors)

        abstract_variable_type = replace(
            UAVariableType(
                node_id=node_id(92), browse_name=QualifiedName(name="AbstractVariableType")
            ),
            attributes={"IsAbstract": True},
        )
        variable = make_variable("Variable", 93, refs=ref("HasTypeDefinition", 92))
        report = validate_model(build_model([abstract_variable_type, variable]))
        assert any(f.code == "TYPEDEF_ABSTRACT_INSTANTIATION" for f in report.errors)

        multi = make_reference_type("Multi", 33, refs=ref("HasSubtype", 34) + ref("HasSubtype", 35))
        report = validate_model(build_model([multi, make_reference_type("A", 34), make_reference_type("B", 35)]))
        assert any(f.code == "REFTYPE_SUPERTYPE_MULTIPLE" for f in report.errors)

    def test_model_uri_must_be_declared_in_namespace_table(self) -> None:
        model = build_model([make_object("A", 1)])
        model.models["http://example.com/Missing/"] = ModelInfo(
            namespace_uri="http://example.com/Missing/"
        )
        report = validate_model(model)
        assert any(f.code == "MODEL_URI_NOT_DECLARED" for f in report.errors)

    def test_required_model_uri_must_be_in_namespace_table(self) -> None:
        owner_uri = "urn:example:owner"
        dependency_uri = "urn:example:dependency"
        model = build_model([])
        model.models[owner_uri] = ModelInfo(
            namespace_uri=owner_uri,
            required_models=(UA_NS, dependency_uri),
        )
        report = validate_model(model)
        assert any(f.code == "REQUIRED_MODEL_URI_NOT_DECLARED" for f in report.errors)

        model.namespaces[dependency_uri] = Namespace(uri=dependency_uri)
        report = validate_model(model)
        assert not any(f.code == "REQUIRED_MODEL_URI_NOT_DECLARED" for f in report.errors)

    def test_shipped_model_requires_namespace_metadata_type_instance(self) -> None:
        metadata_properties = [
            ("NamespaceUri", 10, 12),
            ("NamespaceVersion", 11, 12),
            ("NamespacePublicationDate", 12, 13),
            ("IsNamespaceSubset", 13, 1),
            ("StaticNodeIdTypes", 14, 256),
            ("StaticNumericNodeIdRange", 15, 291),
            ("StaticStringNodeIdPattern", 16, 12),
        ]

        def property_nodes(items: list[tuple[str, int, int]]) -> list[UANode]:
            return [
                replace(
                    make_variable(
                        name,
                        number,
                        data_type=node_id(type_number),
                        refs=ref("HasTypeDefinition", 68),
                    ),
                    parent_node_id=node_id(1),
                    value_xml=(
                        '<Value><String xmlns="http://opcfoundation.org/UA/2008/02/Types.xsd">'
                        f"{UA_NS}</String></Value>"
                        if name == "NamespaceUri"
                        else None
                    ),
                )
                for name, number, type_number in items
            ]

        model = build_model(
            [
                make_object(
                    "UA_Metadata",
                    1,
                    refs=ref("HasTypeDefinition", 11616),
                ),
                make_object_type(
                    "NamespaceMetadataType", 11616, refs=ref("HasSubtype", 58)
                ),
                *property_nodes(metadata_properties),
            ]
        )
        model.models[UA_NS] = ModelInfo(namespace_uri=UA_NS)
        report = validate_model(model)
        assert not any(
            finding.code in {"MODEL_METADATA_MISSING", "MODEL_METADATA_TYPE_MISMATCH"}
            for finding in report.errors
        )

        mismatched_uri_properties = property_nodes(metadata_properties)
        mismatched_uri_properties[0] = replace(
            mismatched_uri_properties[0],
            value_xml=(
                '<Value><String xmlns="http://opcfoundation.org/UA/2008/02/Types.xsd">'
                "urn:wrong:namespace</String></Value>"
            ),
        )
        mismatched_uri = build_model(
            [
                make_object("UA_Metadata", 1, refs=ref("HasTypeDefinition", 11616)),
                make_object_type("NamespaceMetadataType", 11616),
                *mismatched_uri_properties,
            ]
        )
        mismatched_uri.models[UA_NS] = ModelInfo(namespace_uri=UA_NS)
        report = validate_model(mismatched_uri)
        assert any(
            finding.code == "MODEL_METADATA_NAMESPACE_URI_MISMATCH" for finding in report.errors
        )

        uri_value_unknown = property_nodes(metadata_properties)
        uri_value_unknown[0] = replace(uri_value_unknown[0], value_xml=None)
        unknown_uri = build_model(
            [
                make_object("UA_Metadata", 1, refs=ref("HasTypeDefinition", 11616)),
                make_object_type("NamespaceMetadataType", 11616),
                *uri_value_unknown,
            ]
        )
        unknown_uri.models[UA_NS] = ModelInfo(namespace_uri=UA_NS)
        report = validate_model(unknown_uri)
        assert any(
            finding.code == "MODEL_METADATA_NAMESPACE_URI_INDETERMINATE"
            for finding in report.indeterminate
        )

        missing = build_model([make_object("Node", 1)])
        missing.models[UA_NS] = ModelInfo(namespace_uri=UA_NS)
        report = validate_model(missing)
        assert any(f.code == "MODEL_METADATA_MISSING" for f in report.errors)

        partial = build_model(
            [
                make_object(
                    "UA_Metadata",
                    1,
                    refs=ref("HasTypeDefinition", 11616),
                ),
                make_object_type("NamespaceMetadataType", 11616),
                *property_nodes(metadata_properties[:-1]),
            ]
        )
        partial.models[UA_NS] = ModelInfo(namespace_uri=UA_NS)
        report = validate_model(partial)
        assert any(f.code == "MODEL_METADATA_PROPERTY_MISSING" for f in report.errors)

        wrong_type = property_nodes(metadata_properties)
        wrong_type[0] = replace(wrong_type[0], data_type=node_id(6))
        mistyped_property = build_model(
            [
                make_object("UA_Metadata", 1, refs=ref("HasTypeDefinition", 11616)),
                make_object_type("NamespaceMetadataType", 11616),
                *wrong_type,
            ]
        )
        mistyped_property.models[UA_NS] = ModelInfo(namespace_uri=UA_NS)
        report = validate_model(mistyped_property)
        assert any(
            f.code == "MODEL_METADATA_PROPERTY_DATATYPE_MISMATCH" for f in report.errors
        )

        duplicate_property = build_model(
            [
                make_object("UA_Metadata", 1, refs=ref("HasTypeDefinition", 11616)),
                make_object_type("NamespaceMetadataType", 11616),
                *property_nodes(metadata_properties),
                *property_nodes([("NamespaceUri", 17, 12)]),
            ]
        )
        duplicate_property.models[UA_NS] = ModelInfo(namespace_uri=UA_NS)
        report = validate_model(duplicate_property)
        assert any(f.code == "MODEL_METADATA_PROPERTY_MULTIPLE" for f in report.errors)

        wrong_class = build_model(
            [
                make_object("UA_Metadata", 1, refs=ref("HasTypeDefinition", 11616)),
                make_object_type("NamespaceMetadataType", 11616),
                replace(make_object("NamespaceUri", 10), parent_node_id=node_id(1)),
                *property_nodes(metadata_properties[1:]),
            ]
        )
        wrong_class.models[UA_NS] = ModelInfo(namespace_uri=UA_NS)
        report = validate_model(wrong_class)
        assert any(
            f.code == "MODEL_METADATA_PROPERTY_CLASS_MISMATCH" for f in report.errors
        )

        mistyped = build_model([make_object("UA_NamespaceMetadata", 1)])
        mistyped.models[UA_NS] = ModelInfo(namespace_uri=UA_NS)
        report = validate_model(mistyped)
        assert any(f.code == "MODEL_METADATA_TYPE_MISMATCH" for f in report.errors)

    def test_model_version_requires_semantic_version_syntax(self) -> None:
        # "01.0.0" reads as a numeric version (padded segments) but is not a
        # SemanticVersionString: an older form.  Outside the pinned target
        # profile it stays visibly indeterminate; the target profile applies
        # the OPC 10000-6 1.05.07 text and fails it.
        model = build_model([make_object("A", 1)])
        model.models[UA_NS] = ModelInfo(namespace_uri=UA_NS, model_version="01.0.0")
        report = validate_model(model)
        assert any(f.code == "MODEL_VERSION_SYNTAX" for f in report.indeterminate)
        assert not any(f.code == "MODEL_VERSION_SYNTAX" for f in report.errors)
        scoped = validate_model(model, model_version_required=True)
        assert any(f.code == "MODEL_VERSION_SYNTAX" for f in scoped.errors)

        invalid_date = build_model([make_object("A", 1)])
        invalid_date.models[UA_NS] = ModelInfo(
            namespace_uri=UA_NS,
            model_version="1.0.0",
            publication_date="not-a-DateTime",
        )
        report = validate_model(invalid_date)
        assert any(f.code == "MODEL_PUBLICATION_DATE_INVALID" for f in report.errors)

    def test_missing_model_version_is_indeterminate(self) -> None:
        mandatory_properties = (
            ("NamespaceUri", 12),
            ("NamespaceVersion", 12),
            ("NamespacePublicationDate", 13),
            ("IsNamespaceSubset", 1),
            ("StaticNodeIdTypes", 256),
            ("StaticNumericNodeIdRange", 291),
            ("StaticStringNodeIdPattern", 12),
        )
        model = build_model(
            [
                make_object("A", 100, refs=ref("HasTypeDefinition", 58)),
                make_object("UA_Metadata", 200, refs=ref("HasTypeDefinition", 11616)),
                make_object_type(
                    "NamespaceMetadataType", 11616, refs=ref("HasSubtype", 58)
                ),
                make_object_type("BaseObjectType", 58),
                UAVariableType(
                    node_id=node_id(62), browse_name=QualifiedName(name="BaseVariableType")
                ),
                UAVariableType(
                    node_id=node_id(68),
                    browse_name=QualifiedName(name="PropertyType"),
                    references=ref("HasSubtype", 62),
                ),
                *[
                    replace(
                        make_variable(
                            name,
                            number,
                            data_type=node_id(type_number),
                            refs=ref("HasTypeDefinition", 68),
                        ),
                        parent_node_id=node_id(200),
                        value_xml=(
                            '<Value><String xmlns="http://opcfoundation.org/UA/2008/02/Types.xsd">'
                            f"{UA_NS}</String></Value>"
                            if name == "NamespaceUri"
                            else None
                        ),
                    )
                    for number, (name, type_number) in enumerate(mandatory_properties, 3)
                ],
            ]
        )
        model.models[UA_NS] = ModelInfo(namespace_uri=UA_NS)
        report = validate_model(model)
        assert report.ok
        assert any(f.code == "MODEL_VERSION_MISSING" for f in report.indeterminate)

        scoped = validate_model(model, model_version_required=True)
        assert any(f.code == "MODEL_VERSION_MISSING" for f in scoped.errors)
        assert not any(f.code == "MODEL_VERSION_MISSING" for f in scoped.indeterminate)

        legacy = validate_model(model, model_version_required=False)
        assert not any(f.code == "MODEL_VERSION_MISSING" for f in legacy.errors)
        assert not any(f.code == "MODEL_VERSION_MISSING" for f in legacy.indeterminate)

    def test_older_model_version_form_is_indeterminate_outside_strict(self) -> None:
        # Corpus-verified older form: the pinned UA-Nodeset ships two-segment
        # ModelVersions (e.g. MDIS "1.3", Energy "1.0").  They read as versions
        # but are not SemanticVersionStrings.
        model = build_model([make_object("A", 1)])
        model.models[UA_NS] = ModelInfo(namespace_uri=UA_NS, model_version="1.3")

        compat = validate_model(model)
        assert any(f.code == "MODEL_VERSION_SYNTAX" for f in compat.indeterminate)
        assert not any(f.code == "MODEL_VERSION_SYNTAX" for f in compat.errors)

        # The pinned target profile applies the 1.05.07 text: an error.
        strict = validate_model(model, model_version_required=True)
        assert any(f.code == "MODEL_VERSION_SYNTAX" for f in strict.errors)
        assert not any(f.code == "MODEL_VERSION_SYNTAX" for f in strict.indeterminate)

        # Legacy analysis keeps the older form visible too, never silent.
        legacy = validate_model(model, model_version_required=False)
        assert any(f.code == "MODEL_VERSION_SYNTAX" for f in legacy.indeterminate)
        assert not any(f.code == "MODEL_VERSION_SYNTAX" for f in legacy.errors)

    def test_unparseable_model_version_fails_in_every_profile(self) -> None:
        # A value that is not a version at all is broken in every edition;
        # the older-form allowance only covers readable numeric spellings.
        model = build_model([make_object("A", 1)])
        model.models[UA_NS] = ModelInfo(namespace_uri=UA_NS, model_version="not-a-version")
        for profile in (None, True, False):
            report = validate_model(model, model_version_required=profile)
            assert any(f.code == "MODEL_VERSION_SYNTAX" for f in report.errors), profile
            assert not any(
                f.code == "MODEL_VERSION_SYNTAX" for f in report.indeterminate
            ), profile

    def test_model_version_beyond_frozen_target_is_visible_only_in_strict(self) -> None:
        # The strict profile validates against the frozen target edition only;
        # a stated newer generation leaves that scope and must not pass silently.
        model = build_model([make_object("A", 1)])
        model.models[UA_NS] = ModelInfo(namespace_uri=UA_NS, model_version="1.6.0")

        strict = validate_model(model, model_version_required=True)
        beyond = [
            f for f in strict.indeterminate if f.code == "MODEL_VERSION_BEYOND_FROZEN_TARGET"
        ]
        assert beyond and "1.6.0" in beyond[0].message
        assert not any(
            f.code == "MODEL_VERSION_BEYOND_FROZEN_TARGET" for f in strict.errors
        )

        # Equal and older cores stay inside the frozen scope.
        for stated in ("1.5.7", "1.4.2", "1.5.6"):
            at = build_model([make_object("A", 1)])
            at.models[UA_NS] = ModelInfo(namespace_uri=UA_NS, model_version=stated)
            report = validate_model(at, model_version_required=True)
            assert not any(
                f.code == "MODEL_VERSION_BEYOND_FROZEN_TARGET" for f in report.indeterminate
            ), stated

        # Compatibility and legacy profiles make no target claim: silent.
        for profile in (None, False):
            compat = validate_model(model, model_version_required=profile)
            assert not any(
                f.code == "MODEL_VERSION_BEYOND_FROZEN_TARGET"
                for f in compat.errors + compat.indeterminate
            ), profile

    def test_prerelease_of_the_target_is_not_beyond_it(self) -> None:
        # SemVer §11: a pre-release precedes the released version of the same
        # core, so 1.5.7-rc.1 is inside the frozen target, not beyond it.
        model = build_model([make_object("A", 1)])
        model.models[UA_NS] = ModelInfo(namespace_uri=UA_NS, model_version="1.5.7-rc.1")
        report = validate_model(model, model_version_required=True)
        assert not any(
            f.code == "MODEL_VERSION_BEYOND_FROZEN_TARGET" for f in report.indeterminate
        )
        assert not any(f.code == "MODEL_VERSION_SYNTAX" for f in report.errors)

    def test_release_status_indeterminate_names_the_stated_edition(self) -> None:
        decl = replace(
            make_variable("Decl", 96),
            modelling_rule=ModellingRule.OPTIONAL,
            attributes={"ReleaseStatus": "Deprecated"},
        )
        # The input's model states an older edition: the indeterminate
        # message names it instead of claiming the edition is unstated.
        model = build_model([decl])
        model.models[UA_NS] = ModelInfo(namespace_uri=UA_NS, model_version="1.4.2")
        report = validate_model(model)
        findings = [
            f
            for f in report.indeterminate
            if f.code == "RELEASE_STATUS_ON_INSTANCE_DECLARATION"
        ]
        assert findings and any("1.4.2" in f.message for f in findings)
        assert not any(f.code == "RELEASE_STATUS_ON_INSTANCE_DECLARATION" for f in report.errors)

        # Without a stated edition the general wording remains.
        plain = validate_model(build_model([decl]))
        plain_findings = [
            f
            for f in plain.indeterminate
            if f.code == "RELEASE_STATUS_ON_INSTANCE_DECLARATION"
        ]
        assert plain_findings
        assert all("states no edition" in f.message for f in plain_findings)

        # A model stating exactly the frozen target edition: the wording must
        # not claim the edition is unknown or out of scope — the profile choice
        # is the only reason the finding stays visible.
        at_target = build_model([decl])
        at_target.models[UA_NS] = ModelInfo(namespace_uri=UA_NS, model_version="1.5.7")
        target_report = validate_model(at_target)
        target_findings = [
            f
            for f in target_report.indeterminate
            if f.code == "RELEASE_STATUS_ON_INSTANCE_DECLARATION"
        ]
        assert target_findings
        assert all("older than the frozen target" not in f.message for f in target_findings)
        assert all("1.5.7" in f.message for f in target_findings)

        # A stated but unparseable ModelVersion is not edition evidence; the
        # wording names it without claiming an older edition.
        broken = build_model([decl])
        broken.models[UA_NS] = ModelInfo(
            namespace_uri=UA_NS, model_version="not-a-version"
        )
        broken_report = validate_model(broken)
        broken_findings = [
            f
            for f in broken_report.indeterminate
            if f.code == "RELEASE_STATUS_ON_INSTANCE_DECLARATION"
        ]
        assert broken_findings
        assert all("older than the frozen target" not in f.message for f in broken_findings)
        assert all("not-a-version" in f.message for f in broken_findings)

    def test_required_model_cycle_uses_only_declared_dependency_edges(self) -> None:
        model = build_model([])
        model.models.update(
            {
                "urn:example:a": ModelInfo(
                    namespace_uri="urn:example:a", required_models=("urn:example:b",)
                ),
                "urn:example:b": ModelInfo(
                    namespace_uri="urn:example:b", required_models=("urn:example:a",)
                ),
            }
        )
        report = validate_model(model)
        cycle = next(f for f in report.errors if f.code == "REQUIRED_MODEL_CYCLE")
        assert "urn:example:a" in cycle.message
        assert "urn:example:b" in cycle.message

        # A normal dependency edge to UA is not itself a cycle. The old attempt inferred
        # cycles from broad namespace relationships and incorrectly rejected this shape.
        valid = build_model([])
        valid.models.update(
            {
                "urn:example:machinery": ModelInfo(
                    namespace_uri="urn:example:machinery",
                    required_models=(UA_NS,),
                ),
                UA_NS: ModelInfo(namespace_uri=UA_NS),
            }
        )
        report = validate_model(valid)
        assert not any(f.code == "REQUIRED_MODEL_CYCLE" for f in report.errors)

    def test_required_model_cycle_is_indeterminate_for_unloaded_dependency(self) -> None:
        model = build_model([])
        model.models["urn:example:a"] = ModelInfo(
            namespace_uri="urn:example:a", required_models=("urn:example:external",)
        )
        report = validate_model(model)
        assert not any(f.code == "REQUIRED_MODEL_CYCLE" for f in report.errors)
        assert any(
            f.code == "REQUIRED_MODEL_CYCLE_INDETERMINATE" for f in report.indeterminate
        )

    def test_required_model_minimum_version_needs_semver_and_publication_date(self) -> None:
        owner_uri = "urn:example:owner"
        dependency_uri = "urn:example:dependency"
        model = build_model([])
        model.models[owner_uri] = ModelInfo(
            namespace_uri=owner_uri,
            required_models=(dependency_uri,),
            required_model_entries=(
                ModelInfo(namespace_uri=dependency_uri, model_version="1.2.3"),
            ),
        )
        report = validate_model(model)
        assert any(
            finding.code == "REQUIRED_MODEL_VERSION_METADATA_INCOMPLETE"
            for finding in report.errors
        )

        invalid_version = build_model([])
        invalid_version.models[owner_uri] = ModelInfo(
            namespace_uri=owner_uri,
            required_model_entries=(
                ModelInfo(
                    namespace_uri=dependency_uri,
                    model_version="01.2.3",
                    publication_date="2025-01-01T00:00:00Z",
                ),
            ),
        )
        report = validate_model(invalid_version)
        assert any(
            finding.code == "REQUIRED_MODEL_VERSION_SYNTAX" for finding in report.errors
        )

        valid = build_model([])
        valid.models[owner_uri] = ModelInfo(
            namespace_uri=owner_uri,
            required_model_entries=(
                ModelInfo(
                    namespace_uri=dependency_uri,
                    model_version="1.2.3",
                    publication_date="2025-01-01T00:00:00Z",
                ),
            ),
        )
        report = validate_model(valid)
        assert not any(
            finding.code.startswith("REQUIRED_MODEL_VERSION_") for finding in report.errors
        )

        invalid_date = build_model([])
        invalid_date.models[owner_uri] = ModelInfo(
            namespace_uri=owner_uri,
            required_model_entries=(
                ModelInfo(
                    namespace_uri=dependency_uri,
                    model_version="1.2.3",
                    publication_date="not-a-DateTime",
                ),
            ),
        )
        report = validate_model(invalid_date)
        assert any(
            finding.code == "REQUIRED_MODEL_PUBLICATION_DATE_INVALID"
            for finding in report.errors
        )

        date_only = build_model([])
        date_only.models[owner_uri] = ModelInfo(
            namespace_uri=owner_uri,
            required_model_entries=(
                ModelInfo(
                    namespace_uri=dependency_uri,
                    publication_date="2025-01-01T00:00:00Z",
                ),
            ),
        )
        report = validate_model(date_only)
        assert any(
            finding.code == "REQUIRED_MODEL_VERSION_APPLICABILITY_INDETERMINATE"
            for finding in report.indeterminate
        )

        def dependency_report(actual_version: str | None, actual_date: str | None):
            dependency_model = build_model(
                [],
                namespaces={
                    owner_uri: Namespace(uri=owner_uri),
                    dependency_uri: Namespace(uri=dependency_uri),
                },
            )
            dependency_model.models.update(
                {
                    owner_uri: ModelInfo(
                        namespace_uri=owner_uri,
                        model_version="1.0.0",
                        required_models=(dependency_uri,),
                        required_model_entries=(
                            ModelInfo(
                                namespace_uri=dependency_uri,
                                model_version="1.2.3",
                                publication_date="2025-01-01T00:00:00Z",
                            ),
                        ),
                    ),
                    dependency_uri: ModelInfo(
                        namespace_uri=dependency_uri,
                        model_version=actual_version,
                        publication_date=actual_date,
                    ),
                }
            )
            return validate_model(dependency_model)

        newer = dependency_report("1.2.4", "2024-01-01T00:00:00Z")
        assert not any(
            finding.code == "REQUIRED_MODEL_VERSION_UNSATISFIED" for finding in newer.errors
        )
        older = dependency_report("1.2.2", "2026-01-01T00:00:00Z")
        assert any(
            finding.code == "REQUIRED_MODEL_VERSION_UNSATISFIED" for finding in older.errors
        )
        same_version_older_date = dependency_report("1.2.3", "2024-12-31T23:59:59Z")
        assert any(
            finding.code == "REQUIRED_MODEL_VERSION_UNSATISFIED"
            for finding in same_version_older_date.errors
        )

    def test_type_definition_class_mismatch(self) -> None:
        variable = make_variable("V", 1, refs=ref("HasTypeDefinition", 2))
        wrong_type = make_object_type("WrongType", 2)
        report = validate_model(build_model([variable, wrong_type]))
        assert any(f.code == "TYPEDEF_CLASS_MISMATCH" for f in report.errors)

    def test_datatype_must_be_datatype(self) -> None:
        variable = make_variable("V", 1, data_type=node_id(2))
        report = validate_model(build_model([variable, make_object("NotAType", 2)]))
        assert any(f.code == "DATATYPE_CLASS_MISMATCH" for f in report.errors)

    def test_missing_datatype(self) -> None:
        variable = make_variable("V", 1, data_type=node_id(999))
        report = validate_model(build_model([variable]))
        assert any(f.code == "DATATYPE_MISSING" for f in report.errors)

    def test_value_rank_and_array_dimensions_constraints(self) -> None:
        base = make_variable("V", 1, data_type=node_id(6))

        invalid_rank = replace(base, value_rank=-4)
        report = validate_model(build_model([invalid_rank]))
        assert any(f.code == "VALUE_RANK_INVALID" for f in report.errors)

        overflowing_rank = replace(base, value_rank=2_147_483_648)
        report = validate_model(build_model([overflowing_rank]))
        assert any(f.code == "VALUE_RANK_INVALID" for f in report.errors)

        wrong_count = replace(base, value_rank=2, array_dimensions=("4",))
        report = validate_model(build_model([wrong_count]))
        assert any(f.code == "ARRAY_DIMENSIONS_RANK_MISMATCH" for f in report.errors)

        scalar_dimensions = replace(base, array_dimensions=("4",))
        report = validate_model(build_model([scalar_dimensions]))
        assert any(f.code == "ARRAY_DIMENSIONS_SCALAR" for f in report.errors)

        invalid_dimension = replace(base, value_rank=1, array_dimensions=("4294967296",))
        report = validate_model(build_model([invalid_dimension]))
        assert any(f.code == "ARRAY_DIMENSION_INVALID" for f in report.errors)

        valid_array = replace(base, value_rank=2, array_dimensions=("0", "3"))
        report = validate_model(build_model([valid_array]))
        assert not any(
            finding.code.startswith(("VALUE_RANK_", "ARRAY_DIMENSION"))
            for finding in report.errors
        )

    def test_builtin_scalar_value_must_match_declared_datatype(self) -> None:
        value = replace(
            make_variable("V", 1, data_type=node_id(6)),
            value_xml='<Value><String xmlns="urn:test">12</String></Value>',
        )
        report = validate_model(build_model([value, make_data_type("Int32", 6)]))
        assert any(f.code == "VALUE_DATATYPE_MISMATCH" for f in report.errors)

    def test_builtin_scalar_value_lexical_form_is_checked(self) -> None:
        value = replace(
            make_variable("V", 1, data_type=node_id(6)),
            value_xml='<Value><Int32 xmlns="urn:test">not-an-integer</Int32></Value>',
        )
        report = validate_model(build_model([value, make_data_type("Int32", 6)]))
        assert any(f.code == "VALUE_LEXICAL_INVALID" for f in report.errors)

    def test_builtin_one_dimensional_array_value_is_checked(self) -> None:
        value = replace(
            replace(make_variable("V", 1, data_type=node_id(6)), value_rank=1),
            value_xml=(
                "<Value><ListOfInt32 xmlns=\"urn:test\"><Int32>1</Int32>"
                "<Int32>2</Int32></ListOfInt32></Value>"
            ),
        )
        report = validate_model(build_model([value, make_data_type("Int32", 6)]))
        assert not any(f.code.startswith("VALUE_") for f in report.errors)

        wrong_tag = replace(
            value,
            value_xml="<Value><ListOfUInt32 xmlns=\"urn:test\"><UInt32>1</UInt32>"
            "</ListOfUInt32></Value>",
        )
        report = validate_model(build_model([wrong_tag, make_data_type("Int32", 6)]))
        assert any(f.code == "VALUE_DATATYPE_MISMATCH" for f in report.errors)

        invalid_item = replace(
            value,
            value_xml=(
                "<Value><ListOfInt32 xmlns=\"urn:test\"><Int32>2147483648</Int32>"
                "</ListOfInt32></Value>"
            ),
        )
        report = validate_model(build_model([invalid_item, make_data_type("Int32", 6)]))
        assert any(f.code == "VALUE_LEXICAL_INVALID" for f in report.errors)

        bounded = replace(value, array_dimensions=("1",))
        report = validate_model(build_model([bounded, make_data_type("Int32", 6)]))
        assert any(f.code == "VALUE_ARRAY_DIMENSION_EXCEEDED" for f in report.errors)

        one_or_more_dimensions = replace(value, value_rank=0)
        report = validate_model(
            build_model([one_or_more_dimensions, make_data_type("Int32", 6)])
        )
        assert not any(f.code.startswith("VALUE_") for f in report.errors)

        scalar_or_one_dimension = replace(
            value,
            value_rank=-3,
            value_xml='<Value><Int32 xmlns="urn:test">2</Int32></Value>',
        )
        report = validate_model(
            build_model([scalar_or_one_dimension, make_data_type("Int32", 6)])
        )
        assert not any(f.code.startswith("VALUE_") for f in report.errors)

    def test_builtin_multidimensional_matrix_value_is_checked(self) -> None:
        value_xml = (
            "<Value><Matrix><Dimensions><Int32>2</Int32><Int32>2</Int32></Dimensions>"
            "<Elements><Int32>1</Int32><Int32>2</Int32><Int32>3</Int32><Int32>4</Int32>"
            "</Elements></Matrix></Value>"
        )
        matrix = replace(
            make_variable("Matrix", 1, data_type=node_id(6)),
            value_rank=2,
            array_dimensions=("2", "2"),
            value_xml=value_xml,
        )
        report = validate_model(build_model([matrix, make_data_type("Int32", 6)]))
        assert not any(f.code.startswith("VALUE_") for f in report.errors)
        assert not any(f.code == "VALUE_CHECK_INDETERMINATE" for f in report.indeterminate)

        for flexible_rank in (0, -2):
            flexible_matrix = replace(matrix, value_rank=flexible_rank)
            report = validate_model(
                build_model([flexible_matrix, make_data_type("Int32", 6)])
            )
            assert not any(f.code.startswith("VALUE_") for f in report.errors)

        scalar_or_vector = replace(matrix, value_rank=-3)
        report = validate_model(
            build_model([scalar_or_vector, make_data_type("Int32", 6)])
        )
        assert any(f.code == "VALUE_DATATYPE_MISMATCH" for f in report.errors)

        wrong_count = replace(
            matrix,
            value_xml=value_xml.replace("<Int32>4</Int32>", ""),
        )
        report = validate_model(build_model([wrong_count, make_data_type("Int32", 6)]))
        assert any(f.code == "VALUE_MATRIX_ELEMENT_COUNT_MISMATCH" for f in report.errors)

        wrong_item = replace(
            matrix,
            value_xml=value_xml.replace("<Int32>4</Int32>", "<String>4</String>"),
        )
        report = validate_model(build_model([wrong_item, make_data_type("Int32", 6)]))
        assert any(f.code == "VALUE_DATATYPE_MISMATCH" for f in report.errors)

        invalid_matrix_dimension = replace(
            matrix,
            value_xml=value_xml.replace("<Int32>2</Int32>", "<Int32>0</Int32>", 1),
        )
        report = validate_model(
            build_model([invalid_matrix_dimension, make_data_type("Int32", 6)])
        )
        assert any(f.code == "VALUE_MATRIX_DIMENSION_INVALID" for f in report.errors)

        exceeds_declared = replace(matrix, array_dimensions=("1", "2"))
        report = validate_model(
            build_model([exceeds_declared, make_data_type("Int32", 6)])
        )
        assert any(f.code == "VALUE_ARRAY_DIMENSION_EXCEEDED" for f in report.errors)

    def test_custom_scalar_value_uses_its_resolved_builtin_base(self) -> None:
        custom_uri = "http://example.com/Custom/"
        custom_type_id = ExpandedNodeId.parse(f"nsu={custom_uri};i=20")
        custom_type = replace(
            make_data_type("CustomInteger", 20),
            node_id=custom_type_id,
            browse_name=QualifiedName(name="CustomInteger", namespace_uri=custom_uri),
            references=ref("HasSubtype", 6),
        )
        value = replace(
            replace(make_variable("V", 1, data_type=custom_type_id), role=NodeRole.ARGUMENT),
            value_xml='<Value><Int32 xmlns="urn:test">12</Int32></Value>',
        )
        int32 = make_data_type("Int32", 6, refs=ref("HasSubtype", 27))
        integer = make_data_type("Integer", 27, refs=ref("HasSubtype", 26))
        number = make_data_type("Number", 26, refs=ref("HasSubtype", 24))
        base_data_type = make_data_type("BaseDataType", 24)
        report = validate_model(
            build_model([value, custom_type, int32, integer, number, base_data_type])
        )
        assert report.ok
        assert not any(finding.code == "VALUE_CHECK_INDETERMINATE" for finding in report.indeterminate)

    def test_simple_and_enum_custom_values_use_builtin_wire_encoding(self) -> None:
        duration = make_data_type("CustomDuration", 20_000, refs=ref("HasSubtype", 11))
        double = make_data_type("Double", 11)
        simple_value = replace(
            make_variable("Duration", 1, data_type=node_id(20_000)),
            value_xml='<Value><Double xmlns="urn:test">2.5</Double></Value>',
        )
        report = validate_model(build_model([duration, double, simple_value]))
        assert not any(
            finding.code.startswith("VALUE_") for finding in report.errors
        ), report.errors
        assert not any(
            finding.code == "VALUE_CHECK_INDETERMINATE" for finding in report.indeterminate
        )

        wrong_simple_encoding = replace(
            simple_value,
            value_xml='<Value><String xmlns="urn:test">2.5</String></Value>',
        )
        report = validate_model(build_model([duration, double, wrong_simple_encoding]))
        assert any(f.code == "VALUE_DATATYPE_MISMATCH" for f in report.errors)

        enumeration = make_data_type(
            "MachineState",
            30,
            refs=ref("HasSubtype", 29),
            definition=Definition(
                kind="Enum",
                enum_values=(EnumValue("Stopped", 0), EnumValue("Running", 1)),
            ),
        )
        enum_base = make_data_type("Enumeration", 29)
        enum_value = replace(
            make_variable("State", 2, data_type=node_id(30)),
            value_xml='<Value><Int32 xmlns="urn:test">1</Int32></Value>',
        )
        report = validate_model(build_model([enumeration, enum_base, enum_value]))
        assert not any(f.code.startswith("VALUE_") for f in report.errors)
        assert not any(
            finding.code == "VALUE_CHECK_INDETERMINATE" for finding in report.indeterminate
        )

        undeclared_enum_value = replace(
            enum_value,
            value_xml='<Value><Int32 xmlns="urn:test">2</Int32></Value>',
        )
        report = validate_model(
            build_model([enumeration, enum_base, undeclared_enum_value])
        )
        assert any(f.code == "VALUE_ENUMERATION_VALUE_INVALID" for f in report.errors)

        wrong_enum_encoding = replace(
            enum_value,
            value_xml='<Value><String xmlns="urn:test">1</String></Value>',
        )
        report = validate_model(build_model([enumeration, enum_base, wrong_enum_encoding]))
        assert any(f.code == "VALUE_DATATYPE_MISMATCH" for f in report.errors)

    def test_datetime_and_bytestring_values_validate_builtin_lexical_forms(self) -> None:
        datetime_type = make_data_type("DateTime", 13)
        bytestring_type = make_data_type("ByteString", 15)
        valid_datetime = replace(
            make_variable("Timestamp", 1, data_type=node_id(13)),
            value_xml='<Value><DateTime>2025-01-02T03:04:05Z</DateTime></Value>',
        )
        invalid_datetime = replace(
            make_variable("BadTimestamp", 2, data_type=node_id(13)),
            value_xml='<Value><DateTime>not-a-date</DateTime></Value>',
        )
        valid_bytes = replace(
            make_variable("Payload", 3, data_type=node_id(15)),
            value_xml='<Value><ByteString>YWJj</ByteString></Value>',
        )
        invalid_bytes = replace(
            make_variable("BadPayload", 4, data_type=node_id(15)),
            value_xml='<Value><ByteString>%%%not-base64%%%</ByteString></Value>',
        )
        report = validate_model(
            build_model(
                [
                    datetime_type,
                    bytestring_type,
                    valid_datetime,
                    invalid_datetime,
                    valid_bytes,
                    invalid_bytes,
                ]
            )
        )
        lexical_errors = [
            finding for finding in report.errors if finding.code == "VALUE_LEXICAL_INVALID"
        ]
        assert len(lexical_errors) == 2
        assert {finding.node_id for finding in lexical_errors} == {
            invalid_datetime.node_id,
            invalid_bytes.node_id,
        }

    def test_guid_nodeid_statuscode_qualifiedname_and_localizedtext_values(self) -> None:
        value_cases = (
            ("Guid", 14, "<Guid><String>550e8400-e29b-41d4-a716-446655440000</String></Guid>"),
            ("NodeId", 17, "<NodeId><Identifier>ns=1;i=42</Identifier></NodeId>"),
            ("StatusCode", 19, "<StatusCode><Code>0</Code></StatusCode>"),
            (
                "QualifiedName",
                20,
                "<QualifiedName><NamespaceIndex>1</NamespaceIndex><Name>Speed</Name></QualifiedName>",
            ),
            (
                "LocalizedText",
                21,
                "<LocalizedText><Locale>en</Locale><Text>Ready</Text></LocalizedText>",
            ),
        )
        nodes = [
            make_data_type(name, number)
            for name, number, _xml in value_cases
        ]
        nodes.extend(
            replace(
                make_variable(name, number + 100, data_type=node_id(number)),
                value_xml=f"<Value>{xml}</Value>",
            )
            for name, number, xml in value_cases
        )
        report = validate_model(build_model(nodes))
        assert not any(f.code.startswith("VALUE_") for f in report.errors), report.errors
        assert not any(f.code == "VALUE_CHECK_INDETERMINATE" for f in report.indeterminate)

        invalid_guid = replace(
            nodes[-5],
            value_xml="<Value><Guid><String>not-a-guid</String></Guid></Value>",
        )
        invalid_node_id = replace(
            nodes[-4],
            value_xml="<Value><NodeId><Identifier>not-a-nodeid</Identifier></NodeId></Value>",
        )
        report = validate_model(build_model([*nodes[:-5], invalid_guid, invalid_node_id]))
        assert sum(f.code == "VALUE_LEXICAL_INVALID" for f in report.errors) == 2

    def test_datavalue_and_diagnosticinfo_builtin_encodings(self) -> None:
        data_value_type = make_data_type("DataValue", 23)
        diagnostic_type = make_data_type("DiagnosticInfo", 25)
        int32 = make_data_type("Int32", 6)
        data_value = replace(
            make_variable("Data", 1, data_type=node_id(23)),
            value_xml=(
                "<Value><DataValue><Value><Value><Int32>7</Int32></Value></Value>"
                "<StatusCode><Code>0</Code></StatusCode>"
                "<SourceTimestamp>2025-01-02T03:04:05Z</SourceTimestamp>"
                "<SourcePicoseconds>12</SourcePicoseconds></DataValue></Value>"
            ),
        )
        diagnostic = replace(
            make_variable("Diagnostic", 2, data_type=node_id(25)),
            value_xml=(
                "<Value><DiagnosticInfo><SymbolicId>1</SymbolicId>"
                "<AdditionalInfo>details</AdditionalInfo>"
                "<InnerStatusCode><Code>0</Code></InnerStatusCode>"
                "</DiagnosticInfo></Value>"
            ),
        )
        report = validate_model(
            build_model([data_value_type, diagnostic_type, int32, data_value, diagnostic])
        )
        assert not any(f.code.startswith("VALUE_") for f in report.errors)
        assert not any(f.code == "VALUE_CHECK_INDETERMINATE" for f in report.indeterminate)

        malformed = replace(
            data_value,
            value_xml=data_value.value_xml.replace(
                "<SourcePicoseconds>12</SourcePicoseconds>",
                "<SourcePicoseconds>65536</SourcePicoseconds>",
            ),
        )
        report = validate_model(
            build_model([data_value_type, diagnostic_type, int32, malformed, diagnostic])
        )
        assert any(f.code == "VALUE_LEXICAL_INVALID" for f in report.errors)

    def test_structure_extension_object_value_checks_typeid_and_scalar_fields(self) -> None:
        structure = make_data_type(
            "Point",
            20_020,
            refs=(
                Reference(target=node_id(22), type_name="HasSubtype", is_forward=False),
                Reference(target=node_id(20_021), type_name="HasEncoding"),
            ),
            definition=Definition(
                kind="Structure",
                name="Point",
                fields=(
                    StructureField("X", node_id(6)),
                    StructureField(
                        "Dimensions",
                        node_id(7),
                        metadata=FieldMetadata(value_rank=1),
                    ),
                ),
            ),
        )
        structure_base = make_data_type("Structure", 22)
        encoding = replace(
            make_data_type("Point_DefaultXml", 20_021),
            role=NodeRole.ENCODING,
            is_encoding=True,
        )
        variable = replace(
            make_variable("Position", 1, data_type=node_id(20_020)),
            value_xml=(
                "<Value><ExtensionObject><TypeId><Identifier>i=20021</Identifier></TypeId>"
                "<Body><Point><X>42</X><Dimensions><UInt32>2</UInt32>"
                "</Dimensions></Point></Body></ExtensionObject></Value>"
            ),
            value_identifiers=(("i=20021", node_id(20_021)),),
        )
        base_nodes = [
            structure,
            structure_base,
            encoding,
            variable,
            make_data_type("Int32", 6),
            make_data_type("UInt32", 7),
        ]
        report = validate_model(build_model(base_nodes))
        assert not any(f.code.startswith("VALUE_") for f in report.errors)
        assert not any(f.code.startswith("VALUE_") for f in report.indeterminate)

        bad_field = replace(
            variable,
            value_xml=variable.value_xml.replace("<X>42</X>", "<X>not-an-integer</X>"),
        )
        report = validate_model(
            build_model([structure, structure_base, encoding, bad_field, *base_nodes[-2:]])
        )
        assert any(f.code == "VALUE_LEXICAL_INVALID" for f in report.errors)

        wrong_encoding = replace(
            variable,
            value_xml=variable.value_xml.replace(
                "<Identifier>i=20021</Identifier>", "<Identifier>i=20022</Identifier>"
            ),
            value_identifiers=(("i=20022", node_id(20_022)),),
        )
        report = validate_model(
            build_model([*base_nodes[:-3], wrong_encoding, *base_nodes[-2:]])
        )
        assert any(f.code == "VALUE_EXTENSIONOBJECT_TYPEID_MISMATCH" for f in report.errors)

    def test_structure_optional_fields_obey_encoding_mask(self) -> None:
        structure = make_data_type(
            "OptionalData",
            20_030,
            refs=(
                Reference(target=node_id(22), type_name="HasSubtype", is_forward=False),
                Reference(target=node_id(20_031), type_name="HasEncoding"),
            ),
            definition=Definition(
                kind="Structure",
                name="OptionalData",
                fields=(
                    StructureField("Required", node_id(6)),
                    StructureField("Optional", node_id(12), is_optional=True),
                ),
            ),
        )
        base = make_data_type("Structure", 22)
        encoding = replace(
            make_data_type("OptionalData_DefaultXml", 20_031), is_encoding=True
        )
        variable = replace(
            make_variable("Value", 1, data_type=node_id(20_030)),
            value_xml=(
                "<Value><ExtensionObject><TypeId><Identifier>i=20031</Identifier></TypeId>"
                "<Body><OptionalData><EncodingMask>1</EncodingMask>"
                "<Required>4</Required><Optional>note</Optional>"
                "</OptionalData></Body></ExtensionObject></Value>"
            ),
            value_identifiers=(("i=20031", node_id(20_031)),),
        )
        nodes = [structure, base, encoding, variable, make_data_type("Int32", 6), make_data_type("String", 12)]
        report = validate_model(build_model(nodes))
        assert not any(f.code.startswith("VALUE_") for f in report.errors), report.errors

        inconsistent_mask = replace(
            variable,
            value_xml=variable.value_xml.replace("<EncodingMask>1</EncodingMask>", "<EncodingMask>0</EncodingMask>"),
        )
        report = validate_model(
            build_model([*nodes[:-3], inconsistent_mask, *nodes[-2:]])
        )
        assert any(f.code == "VALUE_STRUCTURE_ENCODING_MASK_MISMATCH" for f in report.errors)

    def test_union_extension_object_obeys_switch_field(self) -> None:
        union = make_data_type(
            "ValueUnion",
            20_040,
            refs=(
                Reference(target=node_id(22), type_name="HasSubtype", is_forward=False),
                Reference(target=node_id(20_041), type_name="HasEncoding"),
            ),
            definition=Definition(
                kind="Union",
                name="ValueUnion",
                union_alternatives=(
                    UnionAlternative("Number", node_id(6)),
                    UnionAlternative("Text", node_id(12)),
                ),
            ),
        )
        structure_base = make_data_type("Structure", 22)
        encoding = replace(
            make_data_type("ValueUnion_DefaultXml", 20_041), is_encoding=True
        )
        value = replace(
            make_variable("UnionValue", 1, data_type=node_id(20_040)),
            value_xml=(
                "<Value><ExtensionObject><TypeId><Identifier>i=20041</Identifier></TypeId>"
                "<Body><ValueUnion><SwitchField>1</SwitchField><Number>12</Number>"
                "</ValueUnion></Body></ExtensionObject></Value>"
            ),
            value_identifiers=(("i=20041", node_id(20_041)),),
        )
        nodes = [
            union,
            structure_base,
            encoding,
            value,
            make_data_type("Int32", 6),
            make_data_type("String", 12),
        ]
        report = validate_model(build_model(nodes))
        assert not any(f.code.startswith("VALUE_") for f in report.errors)

        invalid_switch = replace(
            value,
            value_xml=value.value_xml.replace("<SwitchField>1</SwitchField>", "<SwitchField>3</SwitchField>"),
        )
        report = validate_model(
            build_model([*nodes[:-3], invalid_switch, *nodes[-2:]])
        )
        assert any(f.code == "VALUE_UNION_SWITCH_INVALID" for f in report.errors)

    def test_integer_backed_optionset_uses_its_unsigned_builtin_encoding(self) -> None:
        option_set = make_data_type(
            "Flags",
            40,
            refs=ref("HasSubtype", 7),
            definition=Definition(
                kind="OptionSet",
                option_set_values=(OptionSetValue("First", 0), OptionSetValue("Second", 1)),
            ),
        )
        uint32 = make_data_type("UInt32", 7)
        value = replace(
            make_variable("Flags", 1, data_type=node_id(40)),
            value_xml='<Value><UInt32 xmlns="urn:test">3</UInt32></Value>',
        )
        report = validate_model(build_model([option_set, uint32, value]))
        assert not any(f.code.startswith("VALUE_") for f in report.errors)
        assert not any(f.code == "VALUE_CHECK_INDETERMINATE" for f in report.indeterminate)

        wrong_encoding = replace(
            value,
            value_xml='<Value><Int32 xmlns="urn:test">3</Int32></Value>',
        )
        report = validate_model(build_model([option_set, uint32, wrong_encoding]))
        assert any(f.code == "VALUE_DATATYPE_MISMATCH" for f in report.errors)

    def test_structured_optionset_validbits_length_matches_value(self) -> None:
        structure_base = make_data_type("Structure", 22)
        option_set_base = make_data_type(
            "OptionSet",
            12755,
            refs=ref("HasSubtype", 22),
            definition=Definition(
                kind="Structure",
                name="OptionSet",
                fields=(
                    StructureField("Value", node_id(15)),
                    StructureField("ValidBits", node_id(15)),
                ),
            ),
        )
        option_set = make_data_type(
            "LargeFlags",
            40,
            refs=(
                *ref("HasSubtype", 12755),
                Reference(target=node_id(41), type_name="HasEncoding"),
            ),
            definition=Definition(
                kind="OptionSet",
                name="LargeFlags",
                option_set_values=(OptionSetValue("HighBit", 64),),
            ),
        )
        encoding = replace(
            make_data_type("LargeFlags_DefaultXml", 41),
            role=NodeRole.ENCODING,
            is_encoding=True,
        )
        value = replace(
            make_variable("Flags", 1, data_type=node_id(40)),
            value_xml=(
                "<Value><ExtensionObject><TypeId><Identifier>i=41</Identifier></TypeId>"
                "<Body><LargeFlags><Value>AQ==</Value><ValidBits>/w==</ValidBits>"
                "</LargeFlags></Body></ExtensionObject></Value>"
            ),
            value_identifiers=(("i=41", node_id(41)),),
        )
        nodes = [
            structure_base,
            option_set_base,
            option_set,
            encoding,
            value,
            make_data_type("ByteString", 15),
        ]
        report = validate_model(build_model(nodes))
        assert not any(f.code.startswith("VALUE_") for f in report.errors)

        wrong_size = replace(
            value,
            value_xml=value.value_xml.replace(
                "<ValidBits>/w==</ValidBits>", "<ValidBits>AQI=</ValidBits>"
            ),
        )
        report = validate_model(build_model([*nodes[:-2], wrong_size, *nodes[-1:]]))
        assert any(
            f.code == "VALUE_OPTIONSET_VALIDBITS_LENGTH_MISMATCH" for f in report.errors
        ), (report.errors, report.indeterminate)

    def test_structured_optionset_repeated_value_field_is_reported(self) -> None:
        # A duplicated Value/ValidBits element must never pass silently: the
        # field loop diagnoses it (declared fields → VALUE_STRUCTURE_FIELD_MULTIPLE)
        # before the OptionSet block stops decoding.
        structure_base = make_data_type("Structure", 22)
        option_set_base = make_data_type(
            "OptionSet",
            12755,
            refs=ref("HasSubtype", 22),
            definition=Definition(
                kind="Structure",
                name="OptionSet",
                fields=(
                    StructureField("Value", node_id(15)),
                    StructureField("ValidBits", node_id(15)),
                ),
            ),
        )
        option_set = make_data_type(
            "LargeFlags",
            40,
            refs=(
                *ref("HasSubtype", 12755),
                Reference(target=node_id(41), type_name="HasEncoding"),
            ),
            definition=Definition(
                kind="OptionSet",
                name="LargeFlags",
                option_set_values=(OptionSetValue("HighBit", 64),),
            ),
        )
        encoding = replace(
            make_data_type("LargeFlags_DefaultXml", 41),
            role=NodeRole.ENCODING,
            is_encoding=True,
        )
        value = replace(
            make_variable("Flags", 1, data_type=node_id(40)),
            value_xml=(
                "<Value><ExtensionObject><TypeId><Identifier>i=41</Identifier></TypeId>"
                "<Body><LargeFlags><Value>AQ==</Value><Value>AQ==</Value>"
                "<ValidBits>/w==</ValidBits></LargeFlags></Body></ExtensionObject></Value>"
            ),
            value_identifiers=(("i=41", node_id(41)),),
        )
        nodes = [
            structure_base,
            option_set_base,
            option_set,
            encoding,
            value,
            make_data_type("ByteString", 15),
        ]
        report = validate_model(build_model(nodes))
        assert any(f.code == "VALUE_STRUCTURE_FIELD_MULTIPLE" for f in report.errors), (
            report.errors,
            report.indeterminate,
        )

    def test_method_argument_names_and_datatypes_are_checked(self) -> None:
        value = (
            "<Value><ListOfExtensionObject>"
            "<ExtensionObject><Body><Argument><Name>item</Name>"
            "<DataType><Identifier>i=6</Identifier></DataType></Argument></Body></ExtensionObject>"
            "<ExtensionObject><Body><Argument><Name>item</Name>"
            "<DataType><Identifier>i=6</Identifier></DataType></Argument></Body></ExtensionObject>"
            "</ListOfExtensionObject></Value>"
        )
        arguments = replace(
            make_variable("InputArguments", 1, data_type=node_id(296)),
            role=NodeRole.ARGUMENT,
            value_xml=value,
            value_identifiers=(("i=6", node_id(6)),),
        )
        report = validate_model(
            build_model([arguments, make_data_type("Argument", 296), make_data_type("Int32", 6)])
        )
        assert any(f.code == "METHOD_ARGUMENT_NAME_DUPLICATE" for f in report.errors)

        missing_data_type = replace(
            arguments,
            value_xml=value.replace(
                "<DataType><Identifier>i=6</Identifier></DataType>", ""
            ),
            value_identifiers=(),
        )
        report = validate_model(
            build_model([missing_data_type, make_data_type("Argument", 296)])
        )
        assert any(
            finding.code == "METHOD_ARGUMENT_DATATYPE_MISSING" for finding in report.errors
        )

        wrong_type = replace(
            arguments,
            value_xml=value.replace("i=6", "i=2"),
            value_identifiers=(("i=2", node_id(2)),),
        )
        report = validate_model(
            build_model(
                [wrong_type, make_data_type("Argument", 296), make_object("NotDataType", 2)]
            )
        )
        assert any(
            f.code == "METHOD_ARGUMENT_DATATYPE_CLASS_MISMATCH" for f in report.errors
        )

    def test_method_declaration_target_must_be_a_method(self) -> None:
        instance = replace(make_method("Run", 1), method_declaration_id=node_id(2))
        report = validate_model(build_model([instance, make_object("NotAMethod", 2)]))
        assert any(f.code == "METHOD_DECLARATION_CLASS_MISMATCH" for f in report.errors)

    def test_user_executable_cannot_exceed_executable(self) -> None:
        invalid = replace(
            make_method("Run", 1),
            attributes={"Executable": "false", "UserExecutable": "true"},
        )
        report = validate_model(build_model([invalid]))
        assert any(
            finding.code == "METHOD_USER_EXECUTABLE_EXCEEDS_EXECUTABLE"
            for finding in report.errors
        )

        malformed = replace(
            invalid,
            attributes={"Executable": "no", "UserExecutable": "false"},
        )
        report = validate_model(build_model([malformed]))
        assert any(
            finding.code == "METHOD_EXECUTABLE_ATTRIBUTE_INVALID" for finding in report.errors
        )

        native_booleans = replace(
            make_method("Run", 2),
            attributes={"Executable": False, "UserExecutable": False},
        )
        report = validate_model(build_model([native_booleans]))
        assert not any(
            finding.code.startswith("METHOD_EXECUTABLE")
            or finding.code == "METHOD_USER_EXECUTABLE_EXCEEDS_EXECUTABLE"
            for finding in report.errors
        )

    def test_user_access_level_cannot_exceed_access_level(self) -> None:
        valid = replace(
            make_variable("Value", 1),
            attributes={"AccessLevel": "3", "UserAccessLevel": "1"},
        )
        report = validate_model(build_model([valid]))
        assert not any(
            finding.code.startswith("USER_ACCESS_LEVEL_")
            or finding.code == "VARIABLE_ACCESS_LEVEL_INVALID"
            for finding in report.errors
        )

        integer_lexemes = replace(
            valid, attributes={"AccessLevel": 3, "UserAccessLevel": 1}
        )
        report = validate_model(build_model([integer_lexemes]))
        assert not any(
            finding.code in {
                "VARIABLE_ACCESS_LEVEL_INVALID",
                "USER_ACCESS_LEVEL_EXCEEDS_ACCESS_LEVEL",
            }
            for finding in report.errors
        )

        invalid = replace(valid, attributes={"AccessLevel": "3", "UserAccessLevel": "5"})
        report = validate_model(build_model([invalid]))
        assert any(
            finding.code == "USER_ACCESS_LEVEL_EXCEEDS_ACCESS_LEVEL"
            for finding in report.errors
        )

        malformed = replace(valid, attributes={"AccessLevel": "read", "UserAccessLevel": "1"})
        report = validate_model(build_model([malformed]))
        assert any(f.code == "VARIABLE_ACCESS_LEVEL_INVALID" for f in report.errors)

        bool_not_uint32 = replace(
            valid, attributes={"AccessLevel": True, "UserAccessLevel": False}
        )
        report = validate_model(build_model([bool_not_uint32]))
        assert any(f.code == "VARIABLE_ACCESS_LEVEL_INVALID" for f in report.errors)

    def test_method_requires_object_owner_and_unique_declaration_children(self) -> None:
        unowned = make_method("Unowned", 1)
        report = validate_model(build_model([unowned]))
        assert any(f.code == "METHOD_HASCOMPONENT_OWNER_MISSING" for f in report.errors)

        method = make_method(
            "Run",
            10,
            refs=(
                Reference(target=node_id(11), type_name="HasComponent"),
                Reference(target=node_id(12), type_name="HasComponent"),
            ),
        )
        owner_type = make_object_type(
            "MachineType",
            20,
            refs=(Reference(target=node_id(10), type_name="HasComponent"),),
        )
        first = make_object("Duplicate", 11)
        second = make_object("Duplicate", 12)
        report = validate_model(build_model([owner_type, method, first, second]))
        assert not any(f.code == "METHOD_HASCOMPONENT_OWNER_MISSING" for f in report.errors)
        assert any(
            f.code == "METHOD_INSTANCE_DECLARATION_BROWSENAME_DUPLICATE"
            for f in report.errors
        )

        wrong_owner = make_variable(
            "NotAnObject",
            30,
            refs=(Reference(target=node_id(10), type_name="HasComponent"),),
        )
        report = validate_model(build_model([wrong_owner, method]))
        assert any(
            f.code == "METHOD_HASCOMPONENT_OWNER_CLASS_MISMATCH" for f in report.errors
        )

    def test_method_signature_must_match_declaration(self) -> None:
        method_args_xml = (
            "<Value><ListOfExtensionObject><ExtensionObject><Body><Argument>"
            "<Name>count</Name><DataType><Identifier>i=6</Identifier></DataType>"
            "<ValueRank>-1</ValueRank><ArrayDimensions />"
            "</Argument></Body></ExtensionObject></ListOfExtensionObject></Value>"
        )

        def argument_property(number: int, parent: int, rank: int) -> UANode:
            xml = method_args_xml.replace(
                "<ValueRank>-1</ValueRank>", f"<ValueRank>{rank}</ValueRank>"
            )
            if rank > 0:
                xml = xml.replace(
                    "<ArrayDimensions />",
                    "<ArrayDimensions><UInt32>0</UInt32></ArrayDimensions>",
                )
            return replace(
                make_variable("InputArguments", number, data_type=node_id(296)),
                role=NodeRole.ARGUMENT,
                parent_node_id=node_id(parent),
                value_xml=xml,
                value_identifiers=(("i=6", node_id(6)),),
            )

        declaration = make_method("RunDeclaration", 10)
        instance = replace(make_method("Run", 11), method_declaration_id=node_id(10))
        report = validate_model(
            build_model(
                [
                    declaration,
                    instance,
                    argument_property(12, 10, -1),
                    argument_property(13, 11, -1),
                    make_data_type("Argument", 296),
                    make_data_type("Int32", 6),
                ]
            )
        )
        assert not any(f.code == "METHOD_SIGNATURE_MISMATCH" for f in report.errors)

        report = validate_model(
            build_model(
                [
                    declaration,
                    instance,
                    argument_property(12, 10, -1),
                    argument_property(13, 11, 1),
                    make_data_type("Argument", 296),
                    make_data_type("Int32", 6),
                ]
            )
        )
        assert any(f.code == "METHOD_SIGNATURE_MISMATCH" for f in report.errors)

        invalid_dimensions = method_args_xml.replace(
            "<ArrayDimensions />", "<ArrayDimensions><UInt32>2</UInt32></ArrayDimensions>"
        )
        bad_property = replace(
            argument_property(14, 11, -1),
            value_xml=invalid_dimensions,
        )
        report = validate_model(
            build_model(
                [
                    declaration,
                    instance,
                    argument_property(12, 10, -1),
                    bad_property,
                    make_data_type("Argument", 296),
                    make_data_type("Int32", 6),
                ]
            )
        )
        assert any(f.code == "METHOD_ARGUMENT_ARRAY_SHAPE_INVALID" for f in report.errors)

        overflowing_rank = replace(
            argument_property(15, 11, -1),
            value_xml=method_args_xml.replace(
                "<ValueRank>-1</ValueRank>", "<ValueRank>2147483648</ValueRank>"
            ),
        )
        report = validate_model(
            build_model(
                [
                    instance,
                    overflowing_rank,
                    make_data_type("Argument", 296),
                    make_data_type("Int32", 6),
                ]
            )
        )
        assert any(f.code == "METHOD_ARGUMENT_RANK_INVALID" for f in report.errors), report.errors

        overflowing_dimension = replace(
            argument_property(16, 11, 1),
            value_xml=method_args_xml.replace(
                "<ArrayDimensions />",
                "<ArrayDimensions><UInt32>4294967296</UInt32></ArrayDimensions>",
            ).replace("<ValueRank>-1</ValueRank>", "<ValueRank>1</ValueRank>"),
        )
        report = validate_model(
            build_model(
                [
                    instance,
                    overflowing_dimension,
                    make_data_type("Argument", 296),
                    make_data_type("Int32", 6),
                ]
            )
        )
        assert any(
            f.code == "METHOD_ARGUMENT_ARRAY_DIMENSION_INVALID" for f in report.errors
        )

    def test_missing_argument_value_rank_uses_int32_structure_default(self) -> None:
        value_xml = (
            "<Value><ListOfExtensionObject><ExtensionObject><Body><Argument>"
            "<Name>count</Name><DataType><Identifier>i=6</Identifier></DataType>"
            "<ArrayDimensions />"
            "</Argument></Body></ExtensionObject></ListOfExtensionObject></Value>"
        )
        declaration = make_method("RunDeclaration", 10)
        instance = replace(make_method("Run", 11), method_declaration_id=node_id(10))
        properties = [
            replace(
                make_variable("InputArguments", 12, data_type=node_id(296)),
                role=NodeRole.ARGUMENT,
                parent_node_id=node_id(10),
                value_xml=value_xml,
                value_identifiers=(("i=6", node_id(6)),),
            ),
            replace(
                make_variable("InputArguments", 13, data_type=node_id(296)),
                role=NodeRole.ARGUMENT,
                parent_node_id=node_id(11),
                value_xml=value_xml.replace(
                    "<Name>count</Name>", "<Name>count</Name><ValueRank>0</ValueRank>"
                ),
                value_identifiers=(("i=6", node_id(6)),),
            ),
        ]
        report = validate_model(
            build_model(
                [
                    declaration,
                    instance,
                    *properties,
                    make_data_type("Argument", 296),
                    make_data_type("Int32", 6),
                ]
            )
        )
        assert not any(f.code == "METHOD_SIGNATURE_MISMATCH" for f in report.errors)

    def test_method_argument_description_matches_name_and_datatype(self) -> None:
        args_value = (
            "<Value><ListOfExtensionObject><ExtensionObject><Body><Argument>"
            "<Name>count</Name><DataType><Identifier>i=6</Identifier></DataType>"
            "<ValueRank>-1</ValueRank><ArrayDimensions />"
            "</Argument></Body></ExtensionObject></ListOfExtensionObject></Value>"
        )
        arg_property = replace(
            make_variable("InputArguments", 20, data_type=node_id(296)),
            role=NodeRole.ARGUMENT,
            parent_node_id=node_id(10),
            value_xml=args_value,
            value_identifiers=(("i=6", node_id(6)),),
        )
        description = make_variable("count", 21, data_type=node_id(6))
        method = make_method(
            "Run",
            10,
            refs=(Reference(target=node_id(21), type_name="HasArgumentDescription"),),
        )
        report = validate_model(
            build_model(
                [method, arg_property, description, make_data_type("Argument", 296), make_data_type("Int32", 6)]
            )
        )
        assert not any(
            f.code.startswith("METHOD_ARGUMENT_DESCRIPTION_") for f in report.errors
        )

        optional_method = make_method(
            "Run",
            10,
            refs=(
                Reference(
                    target=node_id(21),
                    type_name="HasOptionalInputArgumentDescription",
                ),
            ),
        )
        optional_report = validate_model(
            build_model(
                [
                    optional_method,
                    arg_property,
                    description,
                    make_data_type("Argument", 296),
                    make_data_type("Int32", 6),
                ]
            )
        )
        assert not any(
            finding.code.startswith(("METHOD_ARGUMENT_DESCRIPTION_", "METHOD_OPTIONAL_INPUT_"))
            for finding in optional_report.errors
        )

        optional_output_method = make_method(
            "Run",
            10,
            refs=(
                Reference(
                    target=node_id(21),
                    type_name="HasOptionalInputArgumentDescription",
                ),
            ),
        )
        optional_output_report = validate_model(
            build_model(
                [
                    optional_output_method,
                    replace(
                        arg_property,
                        node_id=node_id(22),
                        browse_name=QualifiedName(name="OutputArguments"),
                    ),
                    description,
                    make_data_type("Argument", 296),
                    make_data_type("Int32", 6),
                ]
            )
        )
        assert any(
            finding.code == "METHOD_OPTIONAL_INPUT_DESCRIPTION_NOT_INPUT"
            for finding in optional_output_report.errors
        )

        unknown_input = replace(
            arg_property,
            value_xml=(
                "<Value><ListOfExtensionObject><ExtensionObject>"
                "<Body><UnsupportedArgument /></Body></ExtensionObject>"
                "</ListOfExtensionObject></Value>"
            ),
        )
        unknown_report = validate_model(
            build_model(
                [
                    optional_method,
                    unknown_input,
                    description,
                    make_data_type("Argument", 296),
                    make_data_type("Int32", 6),
                ]
            )
        )
        assert any(
            finding.code == "METHOD_OPTIONAL_INPUT_DESCRIPTION_INDETERMINATE"
            for finding in unknown_report.indeterminate
        )
        assert not any(
            finding.code == "METHOD_OPTIONAL_INPUT_DESCRIPTION_NOT_INPUT"
            for finding in unknown_report.errors
        )

        duplicate_output = replace(
            arg_property,
            node_id=node_id(22),
            browse_name=QualifiedName(name="OutputArguments"),
        )
        duplicate_report = validate_model(
            build_model(
                [
                    method,
                    arg_property,
                    duplicate_output,
                    description,
                    make_data_type("Argument", 296),
                    make_data_type("Int32", 6),
                ]
            )
        )
        assert any(
            f.code == "METHOD_ARGUMENT_NAME_DUPLICATE" for f in duplicate_report.errors
        )

        wrong_name = replace(description, browse_name=QualifiedName(name="other"))
        report = validate_model(
            build_model(
                [method, arg_property, wrong_name, make_data_type("Argument", 296), make_data_type("Int32", 6)]
            )
        )
        assert any(
            f.code == "METHOD_ARGUMENT_DESCRIPTION_NAME_MISMATCH" for f in report.errors
        )

        wrong_type = replace(description, data_type=node_id(7))
        report = validate_model(
            build_model(
                [method, arg_property, wrong_type, make_data_type("Argument", 296), make_data_type("Int32", 6), make_data_type("UInt32", 7)]
            )
        )
        assert any(
            f.code == "METHOD_ARGUMENT_DESCRIPTION_DATATYPE_MISMATCH"
            for f in report.errors
        )

        declared_method = make_method(
            "Run",
            10,
            refs=(
                Reference(target=node_id(30), type_name="HasComponent", is_forward=False),
                Reference(target=node_id(21), type_name="HasArgumentDescription"),
            ),
        )
        declaring_type = make_object_type("RunType", 30)
        declaration_nodes = [
            declaring_type,
            declared_method,
            arg_property,
            description,
            make_data_type("Argument", 296),
            make_data_type("Int32", 6),
        ]
        report = validate_model(build_model(declaration_nodes))
        assert any(
            finding.code == "METHOD_ARGUMENT_DESCRIPTION_MODELLING_RULE"
            for finding in report.errors
        )

        mandatory_description = replace(
            description,
            modelling_rule=ModellingRule.MANDATORY,
        )
        declaration_nodes[3] = mandatory_description
        report = validate_model(build_model(declaration_nodes))
        assert not any(
            finding.code == "METHOD_ARGUMENT_DESCRIPTION_MODELLING_RULE"
            for finding in report.errors
        )

        inverse_description = replace(
            description,
            references=(
                Reference(
                    target=node_id(10),
                    type_name="HasArgumentDescription",
                    is_forward=False,
                ),
            ),
        )
        inverse_method = make_method("Run", 10)
        report = validate_model(
            build_model(
                [
                    inverse_method,
                    arg_property,
                    inverse_description,
                    make_data_type("Argument", 296),
                    make_data_type("Int32", 6),
                ]
            )
        )
        assert not any(
            f.code.startswith("METHOD_ARGUMENT_DESCRIPTION_") for f in report.errors
        )

        wrong_source = make_object(
            "NotMethod",
            30,
            refs=(
                Reference(target=node_id(21), type_name="HasArgumentDescription"),
            ),
        )
        report = validate_model(
            build_model(
                [
                    wrong_source,
                    description,
                    make_data_type("Int32", 6),
                ]
            )
        )
        assert any(
            f.code == "METHOD_ARGUMENT_DESCRIPTION_SOURCE_CLASS_MISMATCH"
            for f in report.errors
        )

    def test_structure_field_datatype_missing(self) -> None:
        from tests.conftest import structure_definition

        structure = make_data_type("S", 1, definition=structure_definition((("f", node_id(999)),)))
        report = validate_model(build_model([structure]))
        assert any(f.code == "STRUCT_FIELD_DATATYPE_MISSING" for f in report.errors)

    def test_structure_and_union_members_require_unique_names_and_datatypes(self) -> None:
        invalid_structure = make_data_type(
            "S",
            1,
            definition=Definition(
                kind="Structure",
                fields=(
                    StructureField("Value", node_id(2)),
                    StructureField("Value", node_id(2)),
                ),
            ),
        )
        invalid_union = make_data_type(
            "U",
            3,
            definition=Definition(
                kind="Union",
                fields=(StructureField("Item", node_id(2)),),
                union_alternatives=(UnionAlternative("Item", node_id(2)),),
            ),
        )
        report = validate_model(
            build_model([invalid_structure, invalid_union, make_object("NotDataType", 2)])
        )
        codes_found = {finding.code for finding in report.errors}
        assert "STRUCT_FIELD_DUPLICATE_NAME" in codes_found
        assert "STRUCT_FIELD_DATATYPE_CLASS_MISMATCH" in codes_found
        assert "UNION_ALTERNATIVE_DATATYPE_CLASS_MISMATCH" in codes_found

    def test_enum_duplicate_values_are_rejected(self) -> None:
        definition = Definition(
            kind="Enum",
            enum_values=(EnumValue("Off", 0), EnumValue("Stopped", 0)),
        )
        report = validate_model(build_model([make_data_type("State", 1, definition=definition)]))
        assert any(f.code == "ENUM_DUPLICATE_VALUE" for f in report.errors)

    def test_enum_definition_requires_enumeration_supertype(self) -> None:
        invalid = make_data_type(
            "State",
            20_000,
            refs=ref("HasSubtype", 12),
            definition=Definition(
                kind="Enum",
                enum_values=(EnumValue("Off", 0), EnumValue("On", 1)),
            ),
        )
        report = validate_model(build_model([invalid, make_data_type("String", 12)]))
        assert any(
            finding.code == "DATATYPE_DEFINITION_BASE_MISMATCH" for finding in report.errors
        )

    def test_enum_subtypes_only_restrict_values_and_preserve_text(self) -> None:
        base = make_data_type(
            "BaseState",
            20_000,
            refs=ref("HasSubtype", 29),
            definition=Definition(
                kind="Enum",
                enum_values=(
                    EnumValue("Off", 0, display_name="Off"),
                    EnumValue("On", 1, display_name="On"),
                ),
            ),
        )
        valid = make_data_type(
            "WorkState",
            20_001,
            refs=ref("HasSubtype", 20_000),
            definition=Definition(
                kind="Enum",
                enum_values=(EnumValue("Off", 0, display_name="Off"),),
            ),
        )
        report = validate_model(build_model([base, valid]))
        assert not any(f.code.startswith("ENUM_SUBTYPE_") for f in report.errors)

        added = replace(
            valid,
            definition=Definition(
                kind="Enum",
                enum_values=(
                    EnumValue("Off", 0, display_name="Off"),
                    EnumValue("Paused", 2, display_name="Paused"),
                ),
            ),
        )
        report = validate_model(build_model([base, added]))
        assert any(f.code == "ENUM_SUBTYPE_VALUE_ADDED" for f in report.errors)

        changed_text = replace(
            valid,
            definition=Definition(
                kind="Enum",
                enum_values=(EnumValue("Stopped", 0, display_name="Stopped"),),
            ),
        )
        report = validate_model(build_model([base, changed_text]))
        assert any(f.code == "ENUM_SUBTYPE_TEXT_CHANGED" for f in report.errors)

    def test_enum_empty_or_duplicate_names_are_rejected(self) -> None:
        definition = Definition(
            kind="Enum",
            enum_values=(EnumValue("", 0), EnumValue("Off", 1), EnumValue("Off", 2)),
        )
        report = validate_model(build_model([make_data_type("State", 1, definition=definition)]))
        assert any(f.code == "ENUM_NAME_EMPTY" for f in report.errors)
        assert any(f.code == "ENUM_DUPLICATE_NAME" for f in report.errors)

    def test_option_set_duplicate_values_are_rejected(self) -> None:
        definition = Definition(
            kind="OptionSet",
            option_set_values=(OptionSetValue("Fast", 1), OptionSetValue("Turbo", 1)),
        )
        report = validate_model(build_model([make_data_type("Modes", 1, definition=definition)]))
        assert any(f.code == "OPTIONSET_DUPLICATE_VALUE" for f in report.errors)

    def test_union_alternative_names_must_be_unique(self) -> None:
        definition = Definition(
            kind="Union",
            union_alternatives=(
                UnionAlternative("Value", node_id(1)),
                UnionAlternative("Value", node_id(2)),
            ),
        )
        report = validate_model(build_model([make_data_type("Payload", 1, definition=definition)]))
        assert any(f.code == "UNION_DUPLICATE_NAME" for f in report.errors)

    def test_union_parser_representation_is_valid(self) -> None:
        alternative = UnionAlternative("Value", node_id(2))
        definition = Definition(
            kind="Union",
            fields=(StructureField("Value", node_id(2)),),
            union_alternatives=(alternative,),
        )
        report = validate_model(
            build_model([make_data_type("Payload", 1, definition=definition), make_data_type("Value", 2)])
        )
        assert not any(
            finding.code == "DATATYPE_DEFINITION_SHAPE_MISMATCH" for finding in report.errors
        )

        inconsistent = Definition(
            kind="Union",
            fields=(StructureField("Value", node_id(2)),),
            union_alternatives=(UnionAlternative("Value", node_id(3)),),
        )
        mismatch = validate_model(
            build_model(
                [
                    make_data_type("Payload", 4, definition=inconsistent),
                    make_data_type("Int32", 2),
                    make_data_type("String", 3),
                ]
            )
        )
        assert any(f.code == "UNION_FIELD_METADATA_MISMATCH" for f in mismatch.errors)

    def test_union_alternative_may_use_an_omitted_standard_datatype(self) -> None:
        union = make_data_type(
            "Payload",
            42,
            refs=ref("HasSubtype", 22),
            definition=Definition(
                kind="Union",
                union_alternatives=(UnionAlternative("Number", node_id(6)),),
            ),
        )
        structure_base = make_data_type("Structure", 22, refs=ref("HasSubtype", 24))
        report = validate_model(build_model([union, structure_base]))
        assert not any(
            finding.code == "UNION_ALTERNATIVE_DATATYPE_MISSING" for finding in report.errors
        )

    def test_structure_definition_flags_need_a_table_f13_mapping(self) -> None:
        optional_direct = StructureField("Maybe", node_id(12), is_optional=True)
        optional_metadata = replace(
            StructureField("MaybeTwo", node_id(12)),
            metadata=FieldMetadata(is_optional=True),
        )
        subtyped = replace(
            StructureField("Abstract", node_id(13)),
            metadata=FieldMetadata(allow_sub_types=True),
        )
        combined = make_data_type(
            "BadFlags",
            20_060,
            definition=Definition(kind="Structure", fields=(optional_direct, subtyped)),
        )
        report = validate_model(build_model([combined]))
        assert any(f.code == "DATATYPE_DEFINITION_FLAGS_UNMAPPED" for f in report.errors)

        # Table F.13 maps StructureWithOptionalFields and StructureWithSubtypedValues;
        # each flag alone stays inside the mapping.
        optional_only = make_data_type(
            "OptionalOnly",
            20_061,
            definition=Definition(kind="Structure", fields=(optional_metadata,)),
        )
        report = validate_model(build_model([optional_only]))
        assert not any(
            f.code == "DATATYPE_DEFINITION_FLAGS_UNMAPPED" for f in report.errors
        )

        subtyped_only = make_data_type(
            "SubtypedOnly",
            20_062,
            definition=Definition(kind="Structure", fields=(subtyped,)),
        )
        report = validate_model(build_model([subtyped_only]))
        assert not any(
            f.code == "DATATYPE_DEFINITION_FLAGS_UNMAPPED" for f in report.errors
        )

    def test_union_definition_cannot_mark_fields_optional(self) -> None:
        optional_alternative = replace(
            UnionAlternative("Maybe", node_id(12)), is_optional=True
        )
        union = make_data_type(
            "OptionalUnion",
            20_063,
            definition=Definition(
                kind="Union",
                fields=(StructureField("Maybe", node_id(12), is_optional=True),),
                union_alternatives=(optional_alternative,),
            ),
        )
        report = validate_model(build_model([union]))
        assert any(f.code == "DATATYPE_DEFINITION_FLAGS_UNMAPPED" for f in report.errors)

        # The two mapped union rows keep IsOptional false; AllowSubTypes stays available
        # (UnionWithSubtypedValues).
        subtyped_union = make_data_type(
            "SubtypedUnion",
            20_064,
            definition=Definition(
                kind="Union",
                fields=(StructureField("Abstract", node_id(13)),),
                union_alternatives=(
                    replace(
                        UnionAlternative("Abstract", node_id(13)),
                        metadata=FieldMetadata(allow_sub_types=True),
                    ),
                ),
            ),
        )
        plain_union = make_data_type(
            "PlainUnion",
            20_065,
            definition=Definition(
                kind="Union",
                fields=(StructureField("Number", node_id(6)),),
                union_alternatives=(UnionAlternative("Number", node_id(6)),),
            ),
        )
        report = validate_model(build_model([subtyped_union, plain_union]))
        assert not any(
            f.code == "DATATYPE_DEFINITION_FLAGS_UNMAPPED" for f in report.errors
        )

    def test_is_optional_forbidden_on_enum_union_optionset_members(self) -> None:
        enum_node = make_data_type(
            "State",
            20_070,
            definition=Definition(
                kind="Enum",
                enum_values=(
                    EnumValue("Off", 0),
                    EnumValue("On", 1, metadata=FieldMetadata(is_optional=True)),
                ),
            ),
        )
        option_set = make_data_type(
            "Modes",
            20_071,
            definition=Definition(
                kind="OptionSet",
                option_set_values=(
                    OptionSetValue("Fast", 1, metadata=FieldMetadata(is_optional=True)),
                ),
            ),
        )
        union = make_data_type(
            "Payload",
            20_072,
            definition=Definition(
                kind="Union",
                union_alternatives=(
                    UnionAlternative("Direct", node_id(12), is_optional=True),
                    UnionAlternative(
                        "Metadata", node_id(6), metadata=FieldMetadata(is_optional=True)
                    ),
                ),
            ),
        )
        report = validate_model(build_model([enum_node, option_set, union]))
        findings = [
            f for f in report.errors if f.code == "DATATYPE_FIELD_OPTIONAL_FORBIDDEN"
        ]
        assert len(findings) == 4

        # Structure fields may stay optional: Table F.13 maps StructureWithOptionalFields.
        structure = make_data_type(
            "OptionalData",
            20_073,
            definition=Definition(
                kind="Structure",
                fields=(StructureField("Maybe", node_id(12), is_optional=True),),
            ),
        )
        report = validate_model(build_model([structure]))
        assert not any(
            f.code == "DATATYPE_FIELD_OPTIONAL_FORBIDDEN" for f in report.errors
        )

    def test_allow_subtypes_omitted_for_enum_optionset_members(self) -> None:
        enum_node = make_data_type(
            "State",
            20_080,
            definition=Definition(
                kind="Enum",
                enum_values=(
                    EnumValue("On", 1, metadata=FieldMetadata(allow_sub_types=True)),
                ),
            ),
        )
        option_set = make_data_type(
            "Modes",
            20_081,
            definition=Definition(
                kind="OptionSet",
                option_set_values=(
                    OptionSetValue("Fast", 1, metadata=FieldMetadata(allow_sub_types=True)),
                ),
            ),
        )
        report = validate_model(build_model([enum_node, option_set]))
        findings = [
            f
            for f in report.errors
            if f.code == "DATATYPE_FIELD_ALLOW_SUBTYPES_FORBIDDEN"
        ]
        assert len(findings) == 2

        # Table F.13 maps UnionWithSubtypedValues and StructureWithSubtypedValues, so
        # neither union alternatives nor structure fields are covered by the prohibition.
        union = make_data_type(
            "Payload",
            20_082,
            definition=Definition(
                kind="Union",
                union_alternatives=(
                    replace(
                        UnionAlternative("Abstract", node_id(13)),
                        metadata=FieldMetadata(allow_sub_types=True),
                    ),
                ),
            ),
        )
        structure = make_data_type(
            "Holder",
            20_083,
            definition=Definition(
                kind="Structure",
                fields=(
                    replace(
                        StructureField("Abstract", node_id(13)),
                        metadata=FieldMetadata(allow_sub_types=True),
                    ),
                ),
            ),
        )
        report = validate_model(build_model([union, structure]))
        assert not any(
            f.code == "DATATYPE_FIELD_ALLOW_SUBTYPES_FORBIDDEN" for f in report.errors
        )

    def test_optionset_subtype_must_repeat_base_bits(self) -> None:
        base = make_data_type(
            "BaseModes",
            20_090,
            refs=ref("HasSubtype", 12_755),
            definition=Definition(
                kind="OptionSet",
                option_set_values=(
                    OptionSetValue("Slow", 1),
                    OptionSetValue("Fast", 2),
                    OptionSetValue("Turbo", 4),
                ),
            ),
        )
        missing_bits = make_data_type(
            "Missing",
            20_091,
            refs=ref("HasSubtype", 20_090),
            definition=Definition(
                kind="OptionSet",
                option_set_values=(
                    OptionSetValue("Slow", 1),
                    OptionSetValue("Extra", 8),
                ),
            ),
        )
        report = validate_model(build_model([base, missing_bits]))
        findings = [
            f for f in report.errors if f.code == "OPTIONSET_SUBTYPE_VALUE_MISSING"
        ]
        assert len(findings) == 2  # bits 2 and 4 dropped
        assert any("bit 2" in f.message for f in findings)
        assert any("bit 4" in f.message for f in findings)

        # §8.40 lets a subtype add bits and refine semantics; repeating every base bit
        # is all the inclusion rule requires.
        extended = make_data_type(
            "Extended",
            20_092,
            refs=ref("HasSubtype", 20_090),
            definition=Definition(
                kind="OptionSet",
                option_set_values=(
                    OptionSetValue("Slow", 1),
                    OptionSetValue("Fast", 2),
                    OptionSetValue("Turbo", 4),
                    OptionSetValue("Extra", 8),
                ),
            ),
        )
        report = validate_model(build_model([base, extended]))
        assert not any(
            f.code == "OPTIONSET_SUBTYPE_VALUE_MISSING" for f in report.errors
        )

    def test_optionset_subtype_external_base_is_indeterminate(self) -> None:
        external_uri = "http://example.org/external/"
        subtype = make_data_type(
            "VendorModes",
            20_093,
            refs=(
                Reference(
                    reference_type=node_id(45),
                    type_name="HasSubtype",
                    target=node_id(12_755, external_uri),
                    is_forward=False,
                ),
            ),
            definition=Definition(
                kind="OptionSet", option_set_values=(OptionSetValue("Slow", 1),)
            ),
        )
        report = validate_model(
            build_model([subtype]), external=frozenset({external_uri})
        )
        assert any(
            f.code == "OPTIONSET_SUBTYPE_INDETERMINATE" for f in report.indeterminate
        )

    def test_optionset_subtype_ignores_non_optionset_bases(self) -> None:
        values = (OptionSetValue("Slow", 1),)
        no_definition = make_data_type("NoDefinition", 20_101)
        child = make_data_type(
            "Child",
            20_100,
            refs=ref("HasSubtype", 20_101),
            definition=Definition(kind="OptionSet", option_set_values=values),
        )
        structure_base = make_data_type(
            "PlainBase", 20_103, definition=Definition(kind="Structure")
        )
        child_structured = make_data_type(
            "ChildStructured",
            20_102,
            refs=ref("HasSubtype", 20_103),
            definition=Definition(kind="OptionSet", option_set_values=values),
        )
        object_base = make_object("Plain", 20_105)
        child_object = make_data_type(
            "ChildObject",
            20_104,
            refs=ref("HasSubtype", 20_105),
            definition=Definition(kind="OptionSet", option_set_values=values),
        )
        report = validate_model(
            build_model(
                [
                    no_definition,
                    child,
                    structure_base,
                    child_structured,
                    object_base,
                    child_object,
                ]
            )
        )
        assert not any(
            f.code == "OPTIONSET_SUBTYPE_VALUE_MISSING" for f in report.errors
        )

    def test_enum_subtype_restriction_starts_one_level_below_enumeration(self) -> None:
        """§8.14 restricts only enums not directly inheriting from Enumeration.

        The namespace-zero Enumeration DataType carries an empty Definition that parses
        as a Structure, so the first level may define its own values; a deeper subtype
        may only restrict.
        """
        enumeration = make_data_type(
            "Enumeration", 900, definition=Definition(kind="Structure")
        )
        days = make_data_type(
            "Days",
            20_110,
            refs=ref("HasSubtype", 900),
            definition=Definition(
                kind="Enum",
                enum_values=(EnumValue("Mo", 0), EnumValue("Tu", 1)),
            ),
        )
        report = validate_model(build_model([enumeration, days]))
        assert not any(f.code.startswith("ENUM_SUBTYPE_") for f in report.errors)

        workdays = make_data_type(
            "Workdays",
            20_111,
            refs=ref("HasSubtype", 900),
            definition=Definition(
                kind="Enum",
                enum_values=(
                    EnumValue("Mo", 0),
                    EnumValue("Tu", 1),
                    EnumValue("We", 2),
                    EnumValue("Th", 3),
                    EnumValue("Fr", 4),
                ),
            ),
        )
        all_days = make_data_type(
            "AllDays",
            20_112,
            refs=ref("HasSubtype", 20_111),
            definition=Definition(
                kind="Enum",
                enum_values=(EnumValue("Mo", 0), EnumValue("Su", 6)),
            ),
        )
        report = validate_model(build_model([enumeration, workdays, all_days]))
        assert any(f.code == "ENUM_SUBTYPE_VALUE_ADDED" for f in report.errors)

    def test_structure_subtype_extends_the_encoding_mask(self) -> None:
        """§5.3.6: mask bits run over all optional fields, inherited fields first."""
        base = make_data_type(
            "BaseOptional",
            20_120,
            refs=ref("HasSubtype", 22),
            definition=Definition(
                kind="Structure",
                fields=(
                    StructureField("X", node_id(6), is_optional=True),
                    StructureField("Y", node_id(6), is_optional=True),
                ),
            ),
        )
        subtype = make_data_type(
            "SubOptional",
            20_121,
            refs=ref("HasSubtype", 20_120) + ref("HasEncoding", 20_122),
            definition=Definition(
                kind="Structure",
                fields=(StructureField("Z", node_id(6), is_optional=True),),
            ),
        )
        encoding = replace(
            make_data_type("SubOptional_DefaultXml", 20_122), is_encoding=True
        )
        nodes = [
            base,
            subtype,
            encoding,
            make_data_type("Int32", 6),
            make_data_type("Structure", 22),
        ]
        full = replace(
            make_variable("Value", 1, data_type=node_id(20_121)),
            value_xml=(
                "<Value><ExtensionObject><TypeId><Identifier>i=20122</Identifier></TypeId>"
                "<Body><SubOptional><EncodingMask>7</EncodingMask>"
                "<X>1</X><Y>2</Y><Z>3</Z>"
                "</SubOptional></Body></ExtensionObject></Value>"
            ),
            value_identifiers=(("i=20122", node_id(20_122)),),
        )
        # Bit 2 belongs to the subtype's field: the mask runs over inherited optional
        # fields first, so setting only bit 2 encodes Z alone.
        only_subtype_field = replace(
            make_variable("Value", 2, data_type=node_id(20_121)),
            value_xml=(
                "<Value><ExtensionObject><TypeId><Identifier>i=20122</Identifier></TypeId>"
                "<Body><SubOptional><EncodingMask>4</EncodingMask>"
                "<Z>3</Z>"
                "</SubOptional></Body></ExtensionObject></Value>"
            ),
            value_identifiers=(("i=20122", node_id(20_122)),),
        )
        report = validate_model(build_model([*nodes, full, only_subtype_field]))
        assert not any(f.code.startswith("VALUE_") for f in report.errors), report.errors

    def test_structure_encoding_mask_invalid_paths(self) -> None:
        structure = make_data_type(
            "OptionalData",
            20_130,
            refs=ref("HasSubtype", 22) + ref("HasEncoding", 20_131),
            definition=Definition(
                kind="Structure",
                fields=(
                    StructureField("X", node_id(6), is_optional=True),
                    StructureField("Y", node_id(6), is_optional=True),
                ),
            ),
        )
        plain = make_data_type(
            "PlainData",
            20_132,
            refs=ref("HasSubtype", 22) + ref("HasEncoding", 20_133),
            definition=Definition(
                kind="Structure",
                fields=(StructureField("R", node_id(6)),),
            ),
        )
        nodes = [
            structure,
            replace(make_data_type("OptionalData_DefaultXml", 20_131), is_encoding=True),
            plain,
            replace(make_data_type("PlainData_DefaultXml", 20_133), is_encoding=True),
            make_data_type("Int32", 6),
            make_data_type("Structure", 22),
        ]

        def body_variable(node_number: int, encoding_number: int, body: str) -> UAVariable:
            return replace(
                make_variable("Value", 1, data_type=node_id(node_number)),
                value_xml=(
                    "<Value><ExtensionObject>"
                    f"<TypeId><Identifier>i={encoding_number}</Identifier></TypeId>"
                    f"<Body>{body}</Body>"
                    "</ExtensionObject></Value>"
                ),
                value_identifiers=((f"i={encoding_number}", node_id(encoding_number)),),
            )

        missing_mask = "<OptionalData><X>1</X></OptionalData>"
        doubled_mask = (
            "<OptionalData><EncodingMask>1</EncodingMask>"
            "<EncodingMask>1</EncodingMask><X>1</X></OptionalData>"
        )
        text_mask = (
            "<OptionalData><EncodingMask>abc</EncodingMask><X>1</X></OptionalData>"
        )
        oversized_mask = (
            "<OptionalData><EncodingMask>18446744073709551616</EncodingMask>"
            "<X>1</X></OptionalData>"
        )
        spare_bit = "<OptionalData><EncodingMask>8</EncodingMask><X>1</X></OptionalData>"
        mask_without_optional = (
            "<PlainData><EncodingMask>1</EncodingMask><R>1</R></PlainData>"
        )
        cases = [
            (body_variable(20_130, 20_131, missing_mask), "exactly one"),
            (body_variable(20_130, 20_131, doubled_mask), "exactly one"),
            (body_variable(20_130, 20_131, text_mask), "not a UInt64"),
            (body_variable(20_130, 20_131, oversized_mask), "not a UInt64"),
            (body_variable(20_130, 20_131, spare_bit), "do not identify"),
            (
                body_variable(20_132, 20_133, mask_without_optional),
                "only valid",
            ),
        ]
        for variable, fragment in cases:
            report = validate_model(build_model([*nodes, variable]))
            findings = [
                f
                for f in report.errors
                if f.code == "VALUE_STRUCTURE_ENCODING_MASK_INVALID"
            ]
            assert any(fragment in f.message for f in findings), (
                fragment,
                report.errors,
            )

    def test_modelling_rule_on_type_is_rejected(self) -> None:
        type_node = replace(make_object_type("Type", 1), modelling_rule=ModellingRule.MANDATORY)
        report = validate_model(build_model([type_node]))
        assert any(f.code == "MODELLING_RULE_TYPE_NODE" for f in report.errors)

    def test_unknown_definition_kind_is_rejected(self) -> None:
        definition = Definition(kind="Opaque", fields=(StructureField("x", node_id(1)),))
        report = validate_model(build_model([make_data_type("OpaqueType", 1, definition=definition)]))
        assert any(f.code == "DATATYPE_DEFINITION_KIND_UNKNOWN" for f in report.errors)

    def test_mismatched_definition_collections_are_rejected(self) -> None:
        definition = Definition(
            kind="Enum",
            fields=(StructureField("not_an_enum", node_id(1)),),
            enum_values=(EnumValue("Off", 0),),
        )
        report = validate_model(build_model([make_data_type("State", 1, definition=definition)]))
        assert any(f.code == "DATATYPE_DEFINITION_SHAPE_MISMATCH" for f in report.errors)

    def test_subtype_base_missing(self) -> None:
        derived = make_object_type("Derived", 2, refs=ref("HasSubtype", 1))
        report = validate_model(build_model([derived]))
        assert any(f.code == "SUBTYPE_BASE_MISSING" for f in report.errors)

    def test_subtype_class_mismatch(self) -> None:
        base = make_data_type("BaseDataType", 49)
        derived = make_object_type("Derived", 2, refs=ref("HasSubtype", 49))
        report = validate_model(build_model([base, derived]))
        assert any(f.code == "SUBTYPE_CLASS_MISMATCH" for f in report.errors)

    def test_subtype_cycle_detected(self) -> None:
        a = make_object_type("A", 1, refs=ref("HasSubtype", 2))
        b = make_object_type("B", 2, refs=ref("HasSubtype", 1))
        report = validate_model(build_model([a, b]))
        assert any(f.code == "SUBTYPE_CYCLE" for f in report.errors)

    def test_subtype_cycle_behind_a_second_base(self) -> None:
        """A multi-base declaration must not hide a cycle behind the first base."""
        a = make_object_type("A", 1, refs=ref("HasSubtype", 3) + ref("HasSubtype", 2))
        b = make_object_type("B", 2, refs=ref("HasSubtype", 1))
        c = make_object_type("C", 3)
        report = validate_model(build_model([a, b, c]))
        assert any(f.code == "SUBTYPE_CYCLE" for f in report.errors)

    def test_diamond_bases_are_not_a_cycle(self) -> None:
        a = make_object_type("A", 1, refs=ref("HasSubtype", 2) + ref("HasSubtype", 3))
        b = make_object_type("B", 2, refs=ref("HasSubtype", 4))
        c = make_object_type("C", 3, refs=ref("HasSubtype", 4))
        d = make_object_type("D", 4)
        report = validate_model(build_model([a, b, c, d]))
        assert not any(f.code == "SUBTYPE_CYCLE" for f in report.errors)

    def test_reference_type_needs_base(self) -> None:
        custom = UANode(
            node_id=node_id(30),
            browse_name=QualifiedName(name="HasCustomThing"),
            node_class=NodeClass.REFERENCE_TYPE,
            role=NodeRole.BASE_TYPE,
        )
        report = validate_model(build_model([custom]))
        assert any(f.code == "REFTYPE_SUPERTYPE_MISSING" for f in report.errors)

    def test_encoding_must_be_present(self) -> None:
        structure = make_data_type("JobDataType", 2001, refs=ref("HasEncoding", 2010))
        report = validate_model(build_model([structure]))
        assert any(f.code == "ENCODING_MISSING" for f in report.errors)

    def test_encoding_class_mismatch(self) -> None:
        structure = make_data_type("JobDataType", 2001, refs=ref("HasEncoding", 2010))
        not_encoding = make_object("Blob", 2010)
        report = validate_model(build_model([structure, not_encoding]))
        assert any(f.code == "ENCODING_CLASS_MISMATCH" for f in report.errors)

    def test_required_model_warning_distinguishes_unloaded_from_externalized(self) -> None:
        consumer_uri = "http://example.com/Consumer/"
        dependency_uri = "http://example.com/Provider/"
        model = build_model([])
        model.models[consumer_uri] = ModelInfo(
            namespace_uri=consumer_uri,
            required_models=(dependency_uri,),
        )

        unloaded = validate_model(model)
        unloaded_finding = next(
            item for item in unloaded.warnings if item.code == "REQUIRED_MODEL_MISSING"
        )
        assert "not loaded" in unloaded_finding.message
        assert "externalized" not in unloaded_finding.message

        externalized = validate_model(model, external=frozenset({dependency_uri}))
        externalized_finding = next(
            item for item in externalized.warnings if item.code == "REQUIRED_MODEL_MISSING"
        )
        assert "externalized and not loaded" in externalized_finding.message

    def test_namespace_not_declared_is_warning(self) -> None:
        foreign = UANode(
            node_id=ExpandedNodeId.parse("nsu=http://example.com/Other/;i=5"),
            browse_name=QualifiedName(name="Foreign"),
            node_class=NodeClass.OBJECT,
            role=NodeRole.INSTANCE,
            references=ref("HasTypeDefinition", 58),
        )
        report = validate_model(build_model([foreign, make_object_type("BaseObjectType", 58)]))
        assert report.ok  # warnings only
        assert any(f.code == "NAMESPACE_NOT_DECLARED" for f in report.warnings)

    def test_assert_valid_raises(self) -> None:
        model = build_model([make_object("A", 1, refs=ref("HasComponent", 999))])
        with pytest.raises(ValidationError) as excinfo:
            SemanticValidator(model).assert_valid()
        assert any(f.code == "REF_TARGET_MISSING" for f in excinfo.value.findings.errors)

    def test_fixture_model_is_valid(self) -> None:
        from nodeset_linker.repository.model import load_nodesets

        report = validate_model(load_nodesets([DATA / "ua_base.xml", DATA / "machinery.xml"]))
        assert report.ok


class TestReducedModelValidation:
    def test_dropping_a_base_type_blocks_export(self) -> None:
        from nodeset_linker.exporter.nodeset import export
        from nodeset_linker.utils.errors import ExportError

        base = make_object_type("BaseObjectType", 1000)
        derived = make_object_type("MachineType", 1001, refs=ref("HasSubtype", 1000))
        model = build_model([base, derived])
        with pytest.raises(ExportError, match="export blocked"):
            export(model, {derived.node_id}, "out.xml")

    def test_dropping_an_encoding_blocks_export(self) -> None:
        from nodeset_linker.exporter.nodeset import export
        from nodeset_linker.utils.errors import ExportError

        encoding = UADataType(
            node_id=node_id(2010),
            browse_name=QualifiedName(name="JobDataTypeBinaryEncoding"),
            node_class=NodeClass.DATA_TYPE,
            role=NodeRole.ENCODING,
            is_encoding=True,
        )
        structure = make_data_type("JobDataType", 2001, refs=ref("HasEncoding", 2010))
        model = build_model([encoding, structure])
        with pytest.raises(ExportError):
            export(model, {structure.node_id}, "out.xml")


class TestReferenceClassConstraints:
    """Source/target NodeClass constraints of standard ReferenceTypes (Part 3 §7).

    The matrix keys on resolved namespace-zero identifiers, so these tests build
    references with an explicit ``reference_type`` via :func:`std_ref`.
    """

    def test_organizes_source_must_be_object_objecttype_or_view(self) -> None:
        # §7.11: Object, ObjectType or View sources.
        bad = make_variable("Loose", 1, refs=(std_ref(35, node_id(2)),))
        report = validate_model(build_model([bad, make_object("Folder", 2)]))
        assert any(f.code == "ORGANIZES_SOURCE_CLASS_MISMATCH" for f in report.errors)

        for source in (
            make_object("ObjectSource", 3),
            make_object_type("TypeSource", 4),
            make_view("ViewSource", 5),
        ):
            with_refs = replace(source, references=(std_ref(35, node_id(6)),))
            report = validate_model(build_model([with_refs, make_object("Folder", 6)]))
            assert not any(
                f.code == "ORGANIZES_SOURCE_CLASS_MISMATCH" for f in report.errors
            )

    def test_modelling_rule_source_must_be_object_variable_or_method(self) -> None:
        # §7.12. The parser folds standard rule references into node attributes,
        # so only models built outside the parser carry id-keyed rule edges.
        bad = make_object_type("TypeSource", 1, refs=(std_ref(37, node_id(2)),))
        report = validate_model(build_model([bad, make_object("Rule", 2)]))
        assert any(f.code == "MODELLING_RULE_SOURCE_CLASS_MISMATCH" for f in report.errors)

        method = make_method("Method", 3, refs=(std_ref(37, node_id(2)),))
        report = validate_model(build_model([method, make_object("Rule", 2)]))
        assert not any(
            f.code == "MODELLING_RULE_SOURCE_CLASS_MISMATCH" for f in report.errors
        )

    def test_hasencoding_source_must_be_datatype(self) -> None:
        # §7.14: a DataType sources its encodings.
        bad = make_object("Object", 1, refs=(std_ref(38, node_id(2)),))
        report = validate_model(build_model([bad, make_data_type("Binary", 2)]))
        assert any(f.code == "HASENCODING_SOURCE_CLASS_MISMATCH" for f in report.errors)

        good = make_data_type("Structure", 3, refs=(std_ref(38, node_id(2)),))
        report = validate_model(build_model([good, make_data_type("Binary", 2)]))
        assert not any(f.code == "HASENCODING_SOURCE_CLASS_MISMATCH" for f in report.errors)

    def test_hascomponent_targets_and_sources(self) -> None:
        # §7.7: targets are Variable, Object or Method; the source rule follows
        # the target class. Method targets are owned by METHOD_HASCOMPONENT_OWNER_*.
        bad_target = make_object("Owner", 1, refs=(std_ref(47, node_id(2)),))
        report = validate_model(build_model([bad_target, make_data_type("Struct", 2)]))
        assert any(f.code == "HASCOMPONENT_TARGET_CLASS_MISMATCH" for f in report.errors)

        bad_source = make_variable("Var", 3, refs=(std_ref(47, node_id(4)),))
        report = validate_model(build_model([bad_source, make_object("Obj", 4)]))
        assert any(f.code == "HASCOMPONENT_SOURCE_CLASS_MISMATCH" for f in report.errors)

        good = make_variable("Var", 5, refs=(std_ref(47, node_id(6)),))
        report = validate_model(build_model([good, make_variable("Val", 6)]))
        assert not any(
            f.code in {"HASCOMPONENT_TARGET_CLASS_MISMATCH", "HASCOMPONENT_SOURCE_CLASS_MISMATCH"}
            for f in report.errors
        )

        method_target = make_variable("Var", 7, refs=(std_ref(47, node_id(8)),))
        report = validate_model(build_model([method_target, make_method("Run", 8)]))
        assert not any(
            f.code == "HASCOMPONENT_SOURCE_CLASS_MISMATCH" for f in report.errors
        )

    def test_has_type_definition_source_must_be_object_or_variable(self) -> None:
        # §7.13. Type-node sources are owned by TYPEDEF_ON_TYPE_NODE_FORBIDDEN and
        # Method sources by METHOD_TYPE_DEFINITION_FORBIDDEN; a View source has no
        # more specific rule and lands here.
        view = make_view("ViewSource", 1, refs=(std_ref(40, node_id(2)),))
        report = validate_model(build_model([view, make_object_type("Type", 2)]))
        assert any(
            f.code == "HASTYPEDEFINITION_SOURCE_CLASS_MISMATCH" for f in report.errors
        )

        method = replace(
            make_method("Run", 3),
            references=(
                Reference(
                    target=node_id(4),
                    reference_type=node_id(40),
                    type_name="HasTypeDefinition",
                ),
            ),
        )
        report = validate_model(build_model([method, make_object_type("Type", 4)]))
        codes = {f.code for f in report.errors}
        assert "HASTYPEDEFINITION_SOURCE_CLASS_MISMATCH" not in codes
        assert "METHOD_TYPE_DEFINITION_FORBIDDEN" in codes

    def test_hierarchical_self_reference(self) -> None:
        # §7.3: no node may reference itself through a hierarchical reference.
        self_ref = Reference(
            target=node_id(1), reference_type=node_id(47), type_name="HasComponent"
        )
        report = validate_model(build_model([make_object("Loopy", 1, refs=(self_ref,))]))
        assert any(f.code == "HIERARCHICAL_SELF_REFERENCE" for f in report.errors)

        # A non-hierarchical self reference stays legal.
        flat = Reference(target=node_id(2), reference_type=node_id(40), type_name="HasTypeDefinition")
        report = validate_model(build_model([make_object("Self", 1, refs=(flat,))]))
        assert not any(f.code == "HIERARCHICAL_SELF_REFERENCE" for f in report.errors)

    def test_cyclic_custom_reference_type_does_not_hang_the_hierarchical_walk(self) -> None:
        vendor = "urn:example:cycle"
        cycle_id = ExpandedNodeId(NodeId.numeric_id(900), vendor)
        cycle = replace(
            make_reference_type("CycleType", 900),
            node_id=cycle_id,
            browse_name=QualifiedName(name="CycleType", namespace_uri=vendor),
            references=(
                Reference(
                    target=cycle_id,
                    reference_type=node_id(45),
                    type_name="HasSubtype",
                    is_forward=False,
                ),
            ),
        )
        loopy = replace(
            make_object("Loopy", 901),
            references=(
                Reference(target=node_id(901), reference_type=cycle_id, type_name="CycleType"),
                # An unnamed, type-less reference is not a hierarchical candidate.
                Reference(target=cycle_id),
            ),
        )
        report = validate_model(build_model([cycle, loopy]))
        assert not any(f.code == "HIERARCHICAL_SELF_REFERENCE" for f in report.errors)

    def test_generates_event_source_warning_and_target_lineage(self) -> None:
        # §7.15/§7.16: the source rule is a warning — the pinned official
        # MachineTool corpus itself sources from Objects — while the target must
        # be the BaseEventType or a fully declared subtype of it.
        base_event = make_object_type("BaseEventType", 2041)
        event_type = make_object_type("MyEventType", 500, refs=ref("HasSubtype", 2041))

        method = make_method("Run", 1, refs=(std_ref(41, node_id(500)),))
        report = validate_model(build_model([method, base_event, event_type]))
        assert not any(
            f.code.startswith("GENERATESEVENT")
            for f in (*report.errors, *report.warnings, *report.indeterminate)
        )

        object_source = make_object("Messages", 2, refs=(std_ref(41, node_id(500)),))
        report = validate_model(build_model([object_source, base_event, event_type]))
        assert any(f.code == "GENERATESEVENT_SOURCE_CLASS_DEVIATION" for f in report.warnings)
        assert not any(
            f.code == "GENERATESEVENT_SOURCE_CLASS_DEVIATION" for f in report.errors
        )

        # The BaseEventType itself is a valid target.
        direct = make_method("Run", 3, refs=(std_ref(41, node_id(2041)),))
        report = validate_model(build_model([direct, base_event]))
        assert not any(f.code.startswith("GENERATESEVENT") for f in report.errors)

        # An ObjectType target outside the lineage is an error.
        plain = make_object_type("PlainType", 501)
        bad_lineage = make_method("Run", 4, refs=(std_ref(41, node_id(501)),))
        report = validate_model(build_model([bad_lineage, base_event, plain]))
        assert any(f.code == "GENERATESEVENT_TARGET_CLASS_MISMATCH" for f in report.errors)

        # A non-ObjectType target is an error.
        wrong_class = make_method("Run", 5, refs=(std_ref(41, node_id(6)),))
        report = validate_model(build_model([wrong_class, base_event, make_variable("Val", 6)]))
        assert any(f.code == "GENERATESEVENT_TARGET_CLASS_MISMATCH" for f in report.errors)

        # An unresolvable base keeps the lineage verdict open.
        half = make_object_type("HalfType", 502, refs=ref("HasSubtype", 999))
        open_lineage = make_method("Run", 7, refs=(std_ref(41, node_id(502)),))
        report = validate_model(build_model([open_lineage, base_event, half]))
        assert any(f.code == "GENERATESEVENT_TARGET_INDETERMINATE" for f in report.indeterminate)

        # AlwaysGeneratesEvent expects Method sources only.
        always_bad = make_object("Messages", 8, refs=(std_ref(3065, node_id(500)),))
        report = validate_model(build_model([always_bad, base_event, event_type]))
        assert any(f.code == "GENERATESEVENT_SOURCE_CLASS_DEVIATION" for f in report.warnings)

        # A cyclic base graph terminates with a definitive (not-subtype) verdict.
        cyclic = make_object_type("CyclicType", 503, refs=ref("HasSubtype", 504))
        cyclic_base = make_object_type("CyclicBase", 504, refs=ref("HasSubtype", 503))
        cyclic_source = make_method("Run", 9, refs=(std_ref(41, node_id(503)),))
        report = validate_model(build_model([cyclic_source, base_event, cyclic, cyclic_base]))
        assert any(f.code == "GENERATESEVENT_TARGET_CLASS_MISMATCH" for f in report.errors)

    def test_hasinterface_constraints(self) -> None:
        # §7.19: Object/ObjectType sources; Interface or BaseInterfaceType-lineage
        # ObjectTypes as targets. A model that never declares BaseInterfaceType
        # cannot verify the lineage — it reports INDETERMINATE instead of guessing.
        bad_source = make_variable("Var", 1, refs=(std_ref(17603, node_id(2)),))
        report = validate_model(build_model([bad_source, make_object("Iface", 2)]))
        assert any(f.code == "HASINTERFACE_SOURCE_CLASS_MISMATCH" for f in report.errors)

        interface_target = replace(make_object("Iface", 3), node_class=NodeClass.INTERFACE)
        ok = make_object("Owner", 4, refs=(std_ref(17603, node_id(3)),))
        report = validate_model(build_model([ok, interface_target]))
        assert not any(
            f.code.startswith("HASINTERFACE")
            for f in (*report.errors, *report.indeterminate)
        )

        base_iface = make_object_type("BaseInterfaceType", 17602)
        iface_type = make_object_type("IMyInterface", 600, refs=ref("HasSubtype", 17602))
        lineage = make_object("Owner", 601, refs=(std_ref(17603, node_id(600)),))
        report = validate_model(build_model([lineage, base_iface, iface_type]))
        assert not any(
            f.code.startswith("HASINTERFACE")
            for f in (*report.errors, *report.indeterminate)
        )

        plain = make_object_type("PlainType", 602)
        bad_lineage = make_object("Owner", 603, refs=(std_ref(17603, node_id(602)),))
        report = validate_model(build_model([bad_lineage, base_iface, plain]))
        assert any(f.code == "HASINTERFACE_TARGET_CLASS_MISMATCH" for f in report.errors)

        # Without a declared BaseInterfaceType the verdict stays open.
        undeclared = make_object("Owner", 604, refs=(std_ref(17603, node_id(600)),))
        report = validate_model(build_model([undeclared, iface_type]))
        assert any(f.code == "HASINTERFACE_TARGET_INDETERMINATE" for f in report.indeterminate)

        # A missing base keeps the lineage verdict open.
        half = make_object_type("HalfInterface", 605, refs=ref("HasSubtype", 998))
        open_lineage = make_object("Owner", 606, refs=(std_ref(17603, node_id(605)),))
        report = validate_model(build_model([open_lineage, base_iface, half]))
        assert any(f.code == "HASINTERFACE_TARGET_INDETERMINATE" for f in report.indeterminate)

        # Non-Interface, non-ObjectType targets are errors.
        wrong_target = make_object("Owner", 607, refs=(std_ref(17603, node_id(608)),))
        report = validate_model(build_model([wrong_target, make_variable("Val", 608)]))
        assert any(f.code == "HASINTERFACE_TARGET_CLASS_MISMATCH" for f in report.errors)

    def test_hasaddin_constraints(self) -> None:
        # §7.20: Object/ObjectType sources, Object targets.
        bad_source = make_variable("Var", 1, refs=(std_ref(17604, node_id(2)),))
        report = validate_model(build_model([bad_source, make_object("AddIn", 2)]))
        assert any(f.code == "HASADDIN_SOURCE_CLASS_MISMATCH" for f in report.errors)

        bad_target = make_object("Owner", 3, refs=(std_ref(17604, node_id(4)),))
        report = validate_model(build_model([bad_target, make_variable("Val", 4)]))
        assert any(f.code == "HASADDIN_TARGET_CLASS_MISMATCH" for f in report.errors)

        good = make_object("Owner", 5, refs=(std_ref(17604, node_id(6)),))
        report = validate_model(build_model([good, make_object("AddIn", 6)]))
        assert not any(f.code.startswith("HASADDIN") for f in report.errors)

    def test_isdeprecated_target_must_be_object(self) -> None:
        # §7.21: IsDeprecated marks deprecated Objects.
        bad = make_object_type("MachineType", 1, refs=(std_ref(23562, node_id(2)),))
        report = validate_model(build_model([bad, make_variable("Old", 2)]))
        assert any(f.code == "ISDEPRECATED_TARGET_CLASS_MISMATCH" for f in report.errors)

        good = make_object_type("MachineType", 3, refs=(std_ref(23562, node_id(4)),))
        report = validate_model(build_model([good, make_object("Old", 4)]))
        assert not any(f.code == "ISDEPRECATED_TARGET_CLASS_MISMATCH" for f in report.errors)

    def test_associatedwith_endpoints_must_be_objects(self) -> None:
        # §7.23: both ends are Objects, whichever direction the reference is written.
        bad_target = make_object("A", 1, refs=(std_ref(24137, node_id(2)),))
        report = validate_model(build_model([bad_target, make_variable("Val", 2)]))
        assert any(f.code == "ASSOCIATEDWITH_CLASS_MISMATCH" for f in report.errors)

        bad_source = make_variable("Val", 3, refs=(std_ref(24137, node_id(4)),))
        report = validate_model(build_model([bad_source, make_object("A", 4)]))
        assert any(f.code == "ASSOCIATEDWITH_CLASS_MISMATCH" for f in report.errors)

        good = make_object("A", 5, refs=(std_ref(24137, node_id(6)),))
        report = validate_model(build_model([good, make_object("B", 6)]))
        assert not any(f.code == "ASSOCIATEDWITH_CLASS_MISMATCH" for f in report.errors)

    def test_has_notifier_target_rules(self) -> None:
        # §7.18: the target of a HasNotifier reference is an Object with
        # SubscribeToEvents set.
        bad_class = make_object("Src", 1, refs=(std_ref(48, node_id(2)),))
        report = validate_model(build_model([bad_class, make_variable("Val", 2)]))
        assert any(f.code == "HASNOTIFIER_TARGET_CLASS_MISMATCH" for f in report.errors)

        missing_bit = replace(
            make_object("Src", 3),
            attributes={"EventNotifier": "1"},
            references=(std_ref(48, node_id(4)),),
        )
        report = validate_model(build_model([missing_bit, make_object("Sub", 4)]))
        assert any(f.code == "HASNOTIFIER_TARGET_NOTIFIER_MISSING" for f in report.errors)

        subscribed = replace(make_object("Sub", 5), attributes={"EventNotifier": "1"})
        notifier = replace(
            make_object("Src", 6),
            attributes={"EventNotifier": "1"},
            references=(std_ref(48, node_id(5)),),
        )
        report = validate_model(build_model([notifier, subscribed]))
        assert not any(f.code.startswith("HASNOTIFIER") for f in report.errors)

        # A dangling target is left to the reference checks, not guessed here.
        dangling = make_object("Src", 7, refs=(std_ref(48, node_id(999)),))
        report = validate_model(build_model([dangling]))
        assert not any(f.code.startswith("HASNOTIFIER") for f in report.errors)
        assert any(f.code == "REF_TARGET_MISSING" for f in report.errors)

    def test_event_notifier_source_check_covers_views(self) -> None:
        # §7.17: Object or View sources of HasEventSource/HasNotifier need the
        # SubscribeToEvents bit; the finding codes stay Object-prefixed.
        view = make_view(
            "ViewSource",
            1,
            refs=(
                Reference(
                    target=node_id(2),
                    reference_type=node_id(36),
                    type_name="HasEventSource",
                ),
            ),
        )
        report = validate_model(build_model([view, make_object("Event", 2)]))
        assert any(
            f.code == "OBJECT_EVENT_NOTIFIER_REQUIRED" and "View" in f.message
            for f in report.errors
        )

        subscribed = replace(view, attributes={"EventNotifier": "1"})
        report = validate_model(build_model([subscribed, make_object("Event", 2)]))
        assert not any(f.code == "OBJECT_EVENT_NOTIFIER_REQUIRED" for f in report.errors)

        invalid = replace(view, attributes={"EventNotifier": "lots"})
        report = validate_model(build_model([invalid, make_object("Event", 2)]))
        assert any(f.code == "OBJECT_EVENT_NOTIFIER_INVALID" for f in report.errors)

    def test_property_may_not_source_any_hierarchical_reference(self) -> None:
        # §5.6.2 + §7.3: the ban extends beyond HasProperty/HasComponent to
        # every HierarchicalReferences subtype.
        owner = make_object("Owner", 10, refs=ref("HasProperty", 11))
        property_node = make_variable(
            "Property",
            11,
            refs=(
                Reference(target=node_id(10), type_name="HasProperty", is_forward=False),
                Reference(
                    target=node_id(12),
                    reference_type=node_id(35),
                    type_name="Organizes",
                ),
                # A name-only reference of unknown type is not a hierarchical
                # candidate — the walk cannot run without an identifier.
                Reference(target=node_id(13), type_name="VendorUnknown"),
            ),
        )
        child = make_object("Child", 12)
        report = validate_model(build_model([owner, property_node, child, make_object("Unknown", 13)]))
        assert any(
            f.code == "PROPERTY_HIERARCHICAL_SOURCE_FORBIDDEN" and "Organizes" in f.message
            for f in report.errors
        )

    def test_reference_type_sources_are_left_to_reference_type_checks(self) -> None:
        # REFTYPE_SOURCE_REFERENCE_FORBIDDEN owns ReferenceType sources; the
        # §7 matrix must not double-report them.
        source = make_reference_type("VendorOrganizes", 910, refs=(std_ref(35, node_id(911)),))
        report = validate_model(build_model([source, make_variable("Var", 911)]))
        codes = {f.code for f in report.errors}
        assert "ORGANIZES_SOURCE_CLASS_MISMATCH" not in codes
        assert "REFTYPE_SOURCE_REFERENCE_FORBIDDEN" in codes

    def test_vendor_reference_types_sharing_standard_names_are_not_policed(self) -> None:
        # The matrix keys on the resolved namespace-zero identifier: a vendor
        # ReferenceType that merely reuses a standard name stays out of the §7
        # checks, and a resolved vendor identifier suppresses the name fallback.
        vendor = "urn:example:vendor-refs"
        vendor_component = ExpandedNodeId(NodeId.numeric_id(900), vendor)
        vendor_rule = ExpandedNodeId(NodeId.numeric_id(904), vendor)
        declared = replace(
            make_reference_type("HasComponent", 900),
            node_id=vendor_component,
            browse_name=QualifiedName(name="HasComponent", namespace_uri=vendor),
        )
        declared_rule = replace(
            make_reference_type("HasModellingRule", 904),
            node_id=vendor_rule,
            browse_name=QualifiedName(name="HasModellingRule", namespace_uri=vendor),
        )
        owner = replace(
            make_object("Owner", 901),
            references=(
                Reference(
                    target=node_id(902),
                    reference_type=vendor_component,
                    type_name="HasComponent",
                ),
                Reference(target=node_id(903), reference_type=vendor_component),
            ),
        )
        report = validate_model(
            build_model(
                [
                    declared,
                    owner,
                    make_data_type("Struct", 902),
                    make_data_type("Other", 903),
                ]
            )
        )
        assert "HASCOMPONENT_TARGET_CLASS_MISMATCH" not in {f.code for f in report.errors}

        type_source = replace(
            make_object_type("TypeSource", 905),
            references=(
                Reference(
                    target=node_id(80),
                    reference_type=vendor_rule,
                    type_name="HasModellingRule",
                ),
            ),
        )
        report = validate_model(
            build_model([declared_rule, type_source, make_object("Rule", 80)])
        )
        assert "MODELLING_RULE_SOURCE_CLASS_MISMATCH" not in {f.code for f in report.errors}


class TestRefinementConstraints:
    """DataTypeRefinement / HasStructuredComponent constraints (Part 3 §7.22, §7.24-§7.30).

    The checks key on resolved namespace-zero identifiers like
    :class:`TestReferenceClassConstraints`; the official 1.05 corpus writes the
    HasFieldDescription/AllowedSubtype declaration edges from the type node
    itself, which the source rule accepts.
    """

    def test_uses_data_type_refinement_source_and_target(self) -> None:
        # §7.24: a Variable sources the refinement, an Object of
        # DataTypeRefinementType (or subtype) receives it, and the binding
        # edge ties the refinement to the DataType the Variable carries.
        refinement = replace(
            make_object("MyRefinement", 2),
            references=(typedef_ref(node_id(19820)),),
        )
        binding = make_data_type("MyBase", 9, refs=(std_ref(19846, node_id(2)),))
        good = make_variable(
            "Setting", 1, data_type=node_id(9), refs=(std_ref(19814, node_id(2)),)
        )
        report = validate_model(build_model([good, refinement, binding]))
        assert not any(
            f.code.startswith("REFINEMENT")
            for f in (*report.errors, *report.indeterminate)
        )

        # A vendor refinement type derived from i=19820 satisfies the target rule too.
        vendor_type = make_object_type("VendorRefinement", 3, refs=ref("HasSubtype", 19820))
        vendor_refinement = replace(
            make_object("VendorRefinementInstance", 4),
            references=(typedef_ref(node_id(3)),),
        )
        vendor_binding = make_data_type("VendorBase", 9, refs=(std_ref(19846, node_id(4)),))
        good_vendor = make_variable(
            "Setting", 5, data_type=node_id(9), refs=(std_ref(19814, node_id(4)),)
        )
        report = validate_model(
            build_model([good_vendor, vendor_type, vendor_refinement, vendor_binding])
        )
        assert not any(
            f.code.startswith("REFINEMENT")
            for f in (*report.errors, *report.indeterminate)
        )

    def test_uses_data_type_refinement_source_rules(self) -> None:
        # §7.24: only Variables source a refinement, and never an
        # InstanceDeclaration — with or without a ModellingRule.
        bad_class = replace(
            make_object("Owner", 1),
            references=(std_ref(19814, node_id(2)),),
        )
        report = validate_model(build_model([bad_class, make_object("Target", 2)]))
        assert any(f.code == "REFINEMENT_SOURCE_CLASS_MISMATCH" for f in report.errors)

        ruled = replace(
            make_variable("Decl", 3),
            modelling_rule=ModellingRule.MANDATORY,
            references=(std_ref(19814, node_id(4)),),
        )
        report = validate_model(build_model([ruled, make_object("Target", 4)]))
        assert any(f.code == "REFINEMENT_SOURCE_INSTANCE_DECLARATION" for f in report.errors)

        # A declaration written as a reversed reference under a type node.
        some_type = make_object_type("SomeType", 6)
        declared = replace(
            make_variable("<X>", 7),
            references=(
                Reference(
                    target=node_id(6),
                    reference_type=node_id(47),
                    type_name="HasComponent",
                    is_forward=False,
                ),
                std_ref(19814, node_id(8)),
            ),
        )
        report = validate_model(
            build_model([some_type, declared, make_object("Target", 8)])
        )
        assert any(f.code == "REFINEMENT_SOURCE_INSTANCE_DECLARATION" for f in report.errors)

        # The same declaration seen from the type side (forward HasComponent).
        forward_type = replace(
            make_object_type("OtherType", 9),
            references=(
                Reference(
                    target=node_id(10),
                    reference_type=node_id(47),
                    type_name="HasComponent",
                ),
            ),
        )
        declared2 = replace(
            make_variable("<Y>", 10),
            references=(std_ref(19814, node_id(11)),),
        )
        report = validate_model(
            build_model([forward_type, declared2, make_object("Target", 11)])
        )
        assert any(f.code == "REFINEMENT_SOURCE_INSTANCE_DECLARATION" for f in report.errors)

    def test_uses_data_type_refinement_target_rules(self) -> None:
        # The target is an Object of DataTypeRefinementType; a missing type
        # definition or an unfinished lineage walk stays INDETERMINATE.
        bad_class = make_variable("Setting", 1, refs=(std_ref(19814, node_id(2)),))
        report = validate_model(build_model([bad_class, make_variable("NotObject", 2)]))
        assert any(f.code == "REFINEMENT_TARGET_CLASS_MISMATCH" for f in report.errors)

        untyped = make_object("Refinement", 3)
        open_source = make_variable("Setting", 4, refs=(std_ref(19814, node_id(3)),))
        report = validate_model(build_model([open_source, untyped]))
        assert any(f.code == "REFINEMENT_TARGET_INDETERMINATE" for f in report.indeterminate)

        plain = replace(
            make_object("PlainRefinement", 6),
            references=(typedef_ref(node_id(7)),),
        )
        plain_type = make_object_type("PlainType", 7)
        bad_lineage = make_variable("Setting", 8, refs=(std_ref(19814, node_id(6)),))
        report = validate_model(build_model([bad_lineage, plain, plain_type]))
        assert any(f.code == "REFINEMENT_TARGET_CLASS_MISMATCH" for f in report.errors)

    def test_uses_subtype_restriction_target_lineage(self) -> None:
        # §7.28: the target is an Object of SubtypeRestrictionType or subtype.
        wrong_base = replace(
            make_object("Wrong", 2),
            references=(typedef_ref(node_id(3)),),
        )
        wrong_type = make_object_type("WrongType", 3)
        source = make_variable("Setting", 1, refs=(std_ref(19818, node_id(2)),))
        report = validate_model(build_model([source, wrong_base, wrong_type]))
        assert any(f.code == "REFINEMENT_TARGET_CLASS_MISMATCH" for f in report.errors)

        right = replace(
            make_object("Right", 5),
            references=(typedef_ref(node_id(19822)),),
        )
        restriction_binding = make_data_type(
            "Restricted", 9, refs=(std_ref(19846, node_id(5)),)
        )
        good_source = make_variable(
            "Setting", 6, data_type=node_id(9), refs=(std_ref(19818, node_id(5)),)
        )
        report = validate_model(
            build_model([good_source, right, restriction_binding])
        )
        assert not any(
            f.code.startswith("REFINEMENT")
            for f in (*report.errors, *report.indeterminate)
        )

    def test_has_field_description_source_and_target(self) -> None:
        # §7.25: the source is an Object of DataTypeRefinementType — the official
        # corpus writes the declaration edge from the type node itself — and the
        # target is a Variable of BaseDataVariableType.
        refinement_type = make_object_type("DataTypeRefinementType", 19820)
        field = replace(
            make_variable("<Field>", 2),
            references=(typedef_ref(node_id(63)),),
        )
        declaration = replace(refinement_type, references=(std_ref(19815, node_id(2)),))
        report = validate_model(build_model([declaration, field]))
        assert not any(
            f.code.startswith("REFINEMENT")
            for f in (*report.errors, *report.indeterminate)
        )

        # A Variable source violates the source class.
        bad_source = replace(
            make_variable("Var", 3),
            references=(std_ref(19815, node_id(4)),),
        )
        report = validate_model(build_model([bad_source, make_variable("Field", 4)]))
        assert any(f.code == "REFINEMENT_SOURCE_CLASS_MISMATCH" for f in report.errors)

        # A vendor refinement ObjectType derived from i=19820 satisfies the rule.
        vendor = replace(
            make_object_type("VendorRefinement", 5),
            references=(*ref("HasSubtype", 19820), std_ref(19815, node_id(6))),
        )
        field2 = replace(
            make_variable("<Field2>", 6),
            references=(typedef_ref(node_id(63)),),
        )
        report = validate_model(build_model([vendor, field2]))
        assert not any(
            f.code.startswith("REFINEMENT")
            for f in (*report.errors, *report.indeterminate)
        )

        # An instance source without a type definition stays indeterminate.
        untyped_source = replace(
            make_object("Untyped", 7),
            references=(std_ref(19815, node_id(8)),),
        )
        field3 = replace(
            make_variable("<Field3>", 8),
            references=(typedef_ref(node_id(63)),),
        )
        report = validate_model(build_model([untyped_source, field3]))
        assert any(f.code == "REFINEMENT_SOURCE_INDETERMINATE" for f in report.indeterminate)

        # Target rules: non-Variable target, typeless target, wrong lineage.
        base_ref = ref("HasSubtype", 19820)
        bad_target = replace(
            make_object_type("Source", 9),
            references=(*base_ref, std_ref(19815, node_id(10))),
        )
        report = validate_model(build_model([bad_target, make_object("NotVariable", 10)]))
        assert any(f.code == "REFINEMENT_TARGET_CLASS_MISMATCH" for f in report.errors)

        typeless_target = replace(
            make_object_type("Source2", 11),
            references=(*base_ref, std_ref(19815, node_id(12))),
        )
        report = validate_model(
            build_model([typeless_target, make_variable("NoTypeDef", 12)])
        )
        assert any(f.code == "REFINEMENT_TARGET_INDETERMINATE" for f in report.indeterminate)

        wrong_lineage = replace(
            make_object_type("Source3", 13),
            references=(*base_ref, std_ref(19815, node_id(14))),
        )
        wrong_field = replace(
            make_variable("<Wrong>", 14),
            references=(typedef_ref(node_id(15)),),
        )
        wrong_field_type = make_object_type("WrongFieldType", 15)
        report = validate_model(
            build_model([wrong_lineage, wrong_field, wrong_field_type])
        )
        assert any(f.code == "REFINEMENT_TARGET_CLASS_MISMATCH" for f in report.errors)

    def test_field_description_subtypes_share_the_source_rules(self) -> None:
        # §7.26/§7.27 are HasFieldDescription subtypes: the class constraints
        # apply unchanged (the optional-field conditions stay follow-ups).
        for number in (19816, 19817):
            bad = replace(
                make_variable("Var", 1),
                references=(std_ref(number, node_id(2)),),
            )
            report = validate_model(build_model([bad, make_variable("Field", 2)]))
            assert any(f.code == "REFINEMENT_SOURCE_CLASS_MISMATCH" for f in report.errors)

    def test_allowed_subtype_constraints(self) -> None:
        # §7.29: SubtypeRestrictionType sources, BaseDataVariableType Variables
        # as targets — the corpus declaration-edge shape.
        restriction_type = make_object_type("SubtypeRestrictionType", 19822)
        field = replace(
            make_variable("<Allowed>", 2),
            references=(typedef_ref(node_id(63)),),
        )
        declaration = replace(restriction_type, references=(std_ref(19819, node_id(2)),))
        report = validate_model(build_model([declaration, field]))
        assert not any(
            f.code.startswith("REFINEMENT")
            for f in (*report.errors, *report.indeterminate)
        )

        bad_source = replace(
            make_variable("Var", 3),
            references=(std_ref(19819, node_id(4)),),
        )
        report = validate_model(build_model([bad_source, make_variable("Field", 4)]))
        assert any(f.code == "REFINEMENT_SOURCE_CLASS_MISMATCH" for f in report.errors)

    def test_has_data_type_refinement_constraints(self) -> None:
        # §7.30: a DataType sources the refinement link, a DataTypeRefinement
        # Object receives it.
        bad_source = replace(
            make_object("Owner", 1),
            references=(std_ref(19846, node_id(2)),),
        )
        report = validate_model(build_model([bad_source, make_object("Refinement", 2)]))
        assert any(f.code == "REFINEMENT_SOURCE_CLASS_MISMATCH" for f in report.errors)

        refinement = replace(
            make_object("MyRefinement", 4),
            references=(typedef_ref(node_id(19820)),),
        )
        structure = make_data_type("MyStruct", 5, refs=(std_ref(19846, node_id(4)),))
        report = validate_model(build_model([structure, refinement]))
        assert not any(
            f.code.startswith("REFINEMENT")
            for f in (*report.errors, *report.indeterminate)
        )

    def test_has_structured_component_constraints(self) -> None:
        # §7.22: Variables and VariableTypes with a Structure DataType expose
        # their fields as Variables (the Structure-DataType condition itself
        # needs the value bridge and stays a documented follow-up).
        bad_source = replace(
            make_object("Owner", 1),
            references=(std_ref(24136, node_id(2)),),
        )
        report = validate_model(build_model([bad_source, make_variable("Field", 2)]))
        assert any(
            f.code == "HASSTRUCTUREDCOMPONENT_SOURCE_CLASS_MISMATCH" for f in report.errors
        )

        bad_target = replace(
            make_variable("Setting", 3),
            references=(std_ref(24136, node_id(4)),),
        )
        report = validate_model(build_model([bad_target, make_object("NotVariable", 4)]))
        assert any(
            f.code == "HASSTRUCTUREDCOMPONENT_TARGET_CLASS_MISMATCH" for f in report.errors
        )

        good = replace(
            make_variable("Setting", 5),
            references=(std_ref(24136, node_id(6)),),
        )
        report = validate_model(build_model([good, make_variable("FieldX", 6)]))
        assert not any(
            f.code.startswith("HASSTRUCTUREDCOMPONENT") for f in report.errors
        )

        variable_type = replace(
            make_object_type("SettingType", 7),
            node_class=NodeClass.VARIABLE_TYPE,
            references=(std_ref(24136, node_id(8)),),
        )
        report = validate_model(build_model([variable_type, make_variable("FieldY", 8)]))
        assert not any(
            f.code.startswith("HASSTRUCTUREDCOMPONENT") for f in report.errors
        )

    def test_refinement_checks_skip_reference_type_sources_and_vendor_names(self) -> None:
        # REFTYPE_SOURCE_REFERENCE_FORBIDDEN owns ReferenceType sources.
        source = make_reference_type("VendorUses", 910, refs=(std_ref(19815, node_id(911)),))
        report = validate_model(build_model([source, make_variable("Field", 911)]))
        codes = {f.code for f in report.errors}
        assert "REFINEMENT_SOURCE_CLASS_MISMATCH" not in codes
        assert "REFTYPE_SOURCE_REFERENCE_FORBIDDEN" in codes

        # A resolved vendor identifier suppresses the name fallback.
        vendor = "urn:example:vendor-refs"
        vendor_uses = ExpandedNodeId(NodeId.numeric_id(900), vendor)
        declared = replace(
            make_reference_type("UsesDataTypeRefinement", 900),
            node_id=vendor_uses,
            browse_name=QualifiedName(name="UsesDataTypeRefinement", namespace_uri=vendor),
        )
        owner = replace(
            make_object("Owner", 901),
            references=(
                Reference(
                    target=node_id(902),
                    reference_type=vendor_uses,
                    type_name="UsesDataTypeRefinement",
                ),
            ),
        )
        report = validate_model(build_model([declared, owner, make_variable("Target", 902)]))
        assert not any(f.code.startswith("REFINEMENT") for f in report.errors)

        # A reversed family edge resolves source and target from the other end.
        refinement = replace(
            make_object("MyRefinement", 3),
            references=(
                typedef_ref(node_id(19820)),
                Reference(
                    target=node_id(2),
                    reference_type=node_id(19814),
                    type_name="UsesDataTypeRefinement",
                    is_forward=False,
                ),
            ),
        )
        binding = make_data_type("MyBase", 9, refs=(std_ref(19846, node_id(3)),))
        source = make_variable("Setting", 2, data_type=node_id(9))
        report = validate_model(build_model([source, refinement, binding]))
        assert not any(
            f.code.startswith("REFINEMENT")
            for f in (*report.errors, *report.indeterminate)
        )

    def test_refinement_source_without_the_required_lineage(self) -> None:
        # An ObjectType whose class matches but whose lineage does not reach
        # DataTypeRefinementType fails the source rule (the walk finishes, so
        # the verdict is definitive rather than indeterminate).
        plain_source = replace(
            make_object_type("PlainSource", 5),
            references=(std_ref(19815, node_id(6)),),
        )
        field = replace(
            make_variable("<Field>", 6),
            references=(typedef_ref(node_id(63)),),
        )
        report = validate_model(build_model([plain_source, field]))
        assert any(
            f.code == "REFINEMENT_SOURCE_CLASS_MISMATCH" and "neither" in f.message
            for f in report.errors
        )

    def test_refinement_checks_leave_missing_endpoints_to_reference_checks(self) -> None:
        # Missing or external endpoints stay with the reference checks: no family
        # finding is guessed for an endpoint that is not in the model.
        dangling_target = replace(
            make_variable("Setting", 1),
            references=(std_ref(19814, node_id(999)),),
        )
        report = validate_model(build_model([dangling_target]))
        assert any(f.code == "REF_TARGET_MISSING" for f in report.errors)
        assert not any(f.code.startswith("REFINEMENT") for f in report.errors)

        # A reversed edge whose source endpoint is missing: the source rule
        # stays quiet, the target rule still judges the holder.
        dangling_source = replace(
            make_object("Refinement", 3),
            references=(
                typedef_ref(node_id(19820)),
                Reference(
                    target=node_id(998),
                    reference_type=node_id(19814),
                    is_forward=False,
                ),
            ),
        )
        report = validate_model(build_model([dangling_source]))
        assert not any(f.code.startswith("REFINEMENT") for f in report.errors)

        # Every family arm leaves a dangling target to the reference checks.
        refinement_type = make_object_type("DataTypeRefinementType", 19820)
        restriction_type = make_object_type("SubtypeRestrictionType", 19822)
        family_sources = {
            19815: refinement_type,
            19818: make_variable("Setting", 21),
            19819: restriction_type,
            19846: make_data_type("MyStruct", 22),
            24136: make_variable("Setting2", 23),
        }
        for number, family_source in family_sources.items():
            with_edge = replace(family_source, references=(std_ref(number, node_id(996)),))
            report = validate_model(build_model([with_edge]))
            assert not any(f.code.startswith("REFINEMENT") for f in report.errors)
            assert not any(
                f.code.startswith("HASSTRUCTUREDCOMPONENT") for f in report.errors
            )

        # The same for the source side of the HasFieldDescription/AllowedSubtype
        # arms, written as reversed edges from a valid BaseDataVariableType holder.
        for number in (19815, 19819):
            holder = replace(
                make_variable("Holder", 31 + number % 10),
                references=(
                    typedef_ref(node_id(63)),
                    Reference(
                        target=node_id(995),
                        reference_type=node_id(number),
                        is_forward=False,
                    ),
                ),
            )
            report = validate_model(build_model([holder]))
            assert not any(f.code.startswith("REFINEMENT") for f in report.errors)

        # Two reversed edges from one holder to the *same* missing source stay
        # with the reference checks: a nonexistent source has no cardinality.
        holder = replace(
            make_object("Holder", 41),
            references=(
                Reference(
                    target=node_id(997),
                    reference_type=node_id(19814),
                    is_forward=False,
                ),
                Reference(
                    target=node_id(997),
                    reference_type=node_id(19814),
                    is_forward=False,
                ),
            ),
        )
        report = validate_model(build_model([holder]))
        assert not any(
            f.code == "REFINEMENT_SOURCE_CARDINALITY_EXCEEDED" for f in report.errors
        )

    def test_refinement_source_cardinality(self) -> None:
        # §7.24/§7.28: each node sources at most one of the two refinement
        # references — but the same logical edge written from both ends counts
        # once, as official nodesets write it.
        refinement_a = replace(
            make_object("RefinementA", 2),
            references=(typedef_ref(node_id(19820)),),
        )
        refinement_b = replace(
            make_object("RefinementB", 3),
            references=(typedef_ref(node_id(19820)),),
        )
        twice = replace(
            make_variable("Setting", 1),
            references=(std_ref(19814, node_id(2)), std_ref(19814, node_id(3))),
        )
        report = validate_model(build_model([twice, refinement_a, refinement_b]))
        assert any(f.code == "REFINEMENT_SOURCE_CARDINALITY_EXCEEDED" for f in report.errors)

        once = make_variable("Setting", 4, refs=(std_ref(19814, node_id(2)),))
        report = validate_model(build_model([once, refinement_a]))
        assert not any(
            f.code == "REFINEMENT_SOURCE_CARDINALITY_EXCEEDED" for f in report.errors
        )

        paired_source = make_variable("Setting", 5)
        paired = replace(
            refinement_a,
            references=(
                *refinement_a.references,
                Reference(
                    target=node_id(5),
                    reference_type=node_id(19814),
                    is_forward=False,
                ),
            ),
        )
        forward = replace(paired_source, references=(std_ref(19814, node_id(2)),))
        report = validate_model(build_model([forward, paired]))
        assert not any(
            f.code == "REFINEMENT_SOURCE_CARDINALITY_EXCEEDED" for f in report.errors
        )

        # UsesSubtypeRestriction carries the same rule under its own clause.
        restriction_a = replace(
            make_object("RestrictionA", 7),
            references=(typedef_ref(node_id(19822)),),
        )
        restriction_b = replace(
            make_object("RestrictionB", 8),
            references=(typedef_ref(node_id(19822)),),
        )
        twice_19818 = replace(
            make_variable("Setting", 6),
            references=(std_ref(19818, node_id(7)), std_ref(19818, node_id(8))),
        )
        report = validate_model(
            build_model([twice_19818, restriction_a, restriction_b])
        )
        assert any(f.code == "REFINEMENT_SOURCE_CARDINALITY_EXCEEDED" for f in report.errors)

    def test_refinement_target_browsename_duplicate(self) -> None:
        # §7.25/§7.29: two Variables with the same BrowseName may not be
        # referenced from one source — HasFieldDescription subtypes share the
        # duplication namespace with their supertype.
        refinement = replace(
            make_object("Refinement", 2),
            references=(typedef_ref(node_id(19820)),),
        )
        field_a = replace(
            make_variable("<Dup>", 3),
            references=(typedef_ref(node_id(63)),),
        )
        field_b = replace(
            make_variable("<Dup>", 4),
            references=(typedef_ref(node_id(63)),),
        )
        source = replace(
            refinement,
            references=(std_ref(19815, node_id(3)), std_ref(19815, node_id(4))),
        )
        report = validate_model(build_model([source, field_a, field_b]))
        assert any(f.code == "REFINEMENT_TARGET_BROWSENAME_DUPLICATE" for f in report.errors)

        subtype_source = replace(
            refinement,
            references=(std_ref(19816, node_id(3)), std_ref(19817, node_id(4))),
        )
        report = validate_model(build_model([subtype_source, field_a, field_b]))
        assert any(f.code == "REFINEMENT_TARGET_BROWSENAME_DUPLICATE" for f in report.errors)

        field_c = replace(
            make_variable("<Unique>", 5),
            references=(typedef_ref(node_id(63)),),
        )
        distinct = replace(
            refinement,
            references=(std_ref(19815, node_id(3)), std_ref(19815, node_id(5))),
        )
        report = validate_model(build_model([distinct, field_a, field_c]))
        assert not any(
            f.code == "REFINEMENT_TARGET_BROWSENAME_DUPLICATE" for f in report.errors
        )

        # AllowedSubtype enforces the rule within its own family.
        restriction = replace(
            make_object("Restriction", 6),
            references=(typedef_ref(node_id(19822)),),
        )
        allowed_a = replace(
            make_variable("<Allowed>", 7),
            references=(typedef_ref(node_id(63)),),
        )
        allowed_b = replace(
            make_variable("<Allowed>", 8),
            references=(typedef_ref(node_id(63)),),
        )
        allowed_source = replace(
            restriction,
            references=(std_ref(19819, node_id(7)), std_ref(19819, node_id(8))),
        )
        report = validate_model(
            build_model([allowed_source, allowed_a, allowed_b])
        )
        assert any(f.code == "REFINEMENT_TARGET_BROWSENAME_DUPLICATE" for f in report.errors)


def refinement_object(
    browse: str,
    number: int,
    type_id: int = 19820,
    refs: tuple[Reference, ...] = (),
) -> UANode:
    """A refinement Object: the i=19820/i=19822 instantiation plus family edges."""
    return replace(
        make_object(browse, number),
        references=(typedef_ref(node_id(type_id)), *refs),
    )


def datatype_binding(
    datatype_number: int, object_number: int, definition: Definition | None = None
) -> UADataType:
    """A DataType bound to a refinement Object via HasDataTypeRefinement (i=19846).

    §5.8.5.2/§5.8.6.1: the edge's source *is* the refined DataType of the Object.
    """
    return make_data_type(
        "Base",
        datatype_number,
        refs=(std_ref(19846, node_id(object_number)),),
        definition=definition,
    )


def has_subtype_to(base: ExpandedNodeId) -> Reference:
    """The reversed HasSubtype declaration official documents write: a subtype
    states its base with ``IsForward="false"``."""
    return Reference(
        target=base, reference_type=node_id(45), type_name="HasSubtype", is_forward=False
    )


class TestRefinementBridge:
    """The Value/Structure bridge: §7.22/§7.24-§7.29 judged against the binding.

    The refined DataType of a refinement Object is the source of its
    HasDataTypeRefinement (i=19846) edge; the bridge matches the using Variable,
    the declared fields and the §7.22 exposure against that DataType.  Missing
    binding or structure evidence surfaces as ``INDETERMINATE``, never a silent
    pass.
    """

    def test_binding_accepts_both_refinement_types(self) -> None:
        # §5.8.5.2/§5.8.6.1: either refinement type may be the i=19846 target,
        # so the binding-edge target rule accepts DataTypeRefinementType (i=19820)
        # and SubtypeRestrictionType (i=19822) Objects alike.
        for type_id, use_id in ((19820, 19814), (19822, 19818)):
            refinement = refinement_object("MyRefinement", 2, type_id)
            binding = datatype_binding(9, 2)
            usage = make_variable(
                "Setting", 1, data_type=node_id(9), refs=(std_ref(use_id, node_id(2)),)
            )
            report = validate_model(build_model([usage, refinement, binding]))
            assert not any(
                f.code.startswith(("REFINEMENT_TARGET", "REFINEMENT_DATATYPE"))
                for f in (*report.errors, *report.indeterminate)
            ), f"binding to a i={type_id} Object should be accepted"

    def test_two_distinct_bindings_are_ambiguous(self) -> None:
        # §5.8.5.2/§5.8.6.1 bind exactly one DataType per refinement Object;
        # the dependent checks stay quiet instead of cascading a guess.
        refinement = refinement_object("MyRefinement", 2)
        first = datatype_binding(9, 2)
        second = make_data_type("Other", 10, refs=(std_ref(19846, node_id(2)),))
        usage = make_variable(
            "Setting", 1, data_type=node_id(9), refs=(std_ref(19814, node_id(2)),)
        )
        report = validate_model(build_model([usage, refinement, first, second]))
        assert any(f.code == "REFINEMENT_DATATYPE_AMBIGUOUS" for f in report.errors)
        assert not any(
            f.code in {"REFINEMENT_DATATYPE_MISMATCH", "REFINEMENT_DATATYPE_INDETERMINATE"}
            for f in (*report.errors, *report.indeterminate)
        )

    def test_using_variable_must_carry_the_refined_datatype_itself(self) -> None:
        refinement = refinement_object("MyRefinement", 2)
        binding = datatype_binding(9, 2)

        # §7.24: exact NodeId equality — the refined DataType itself passes...
        exact = make_variable(
            "Setting", 1, data_type=node_id(9), refs=(std_ref(19814, node_id(2)),)
        )
        report = validate_model(build_model([exact, refinement, binding]))
        assert not any(
            f.code.startswith("REFINEMENT_DATATYPE")
            for f in (*report.errors, *report.indeterminate)
        )

        # ...a subtype of it does not: the clause names the identical DataType...
        derived_type = make_data_type("Derived", 11, refs=(has_subtype_to(node_id(9)),))
        derived = make_variable(
            "Setting", 1, data_type=node_id(11), refs=(std_ref(19814, node_id(2)),)
        )
        report = validate_model(build_model([derived, refinement, binding, derived_type]))
        assert any(f.code == "REFINEMENT_DATATYPE_MISMATCH" for f in report.errors)

        # ...and without the binding edge the clause cannot be confirmed at all.
        unbound = validate_model(build_model([exact, refinement]))
        assert any(
            f.code == "REFINEMENT_DATATYPE_INDETERMINATE" for f in unbound.indeterminate
        )
        typeless = make_variable("Setting", 1, refs=(std_ref(19814, node_id(2)),))
        report = validate_model(build_model([typeless, refinement, binding]))
        assert any(
            f.code == "REFINEMENT_DATATYPE_INDETERMINATE" for f in report.indeterminate
        )

    def test_subtype_restriction_usage_follows_the_same_rule(self) -> None:
        # §7.28 mirrors §7.24 for the SubtypeRestriction family.
        restriction = refinement_object("MyRestriction", 2, 19822)
        binding = datatype_binding(9, 2)
        wrong = make_variable(
            "Setting", 1, data_type=node_id(10), refs=(std_ref(19818, node_id(2)),)
        )
        other = make_data_type("Other", 10)
        report = validate_model(build_model([wrong, restriction, binding, other]))
        assert any(f.code == "REFINEMENT_DATATYPE_MISMATCH" for f in report.errors)

    def test_field_targets_must_name_a_field_of_the_refined_datatype(self) -> None:
        field_type = make_data_type("Scale", 30)
        refined = datatype_binding(
            9,
            2,
            Definition(
                kind="Structure",
                fields=(StructureField(name="Temp", data_type=node_id(30)),),
            ),
        )
        refinement = refinement_object(
            "MyRefinement", 2, refs=(std_ref(19815, node_id(20)),)
        )

        # §7.25: the name matches regardless of the BrowseName namespace (the
        # operational override of the clause's same-namespace wording, §5.8.5.2
        # matches fields by name), and an omitted ValueRank normalizes to -1 on
        # both sides.
        good = replace(
            make_variable("Temp", 20, data_type=node_id(30)),
            browse_name=QualifiedName(name="Temp", namespace_index=1),
        )
        report = validate_model(build_model([refinement, good, refined, field_type]))
        assert not any(
            f.code.startswith("REFINEMENT_FIELD")
            for f in (*report.errors, *report.indeterminate)
        )

        # ...but the name itself must exist in the refined DataType.
        unknown = make_variable("Pressure", 20, data_type=node_id(30))
        report = validate_model(build_model([refinement, unknown, refined, field_type]))
        assert any(f.code == "REFINEMENT_FIELD_NAME_MISMATCH" for f in report.errors)

    def test_field_datatype_must_match_or_be_a_subtype(self) -> None:
        field_type = make_data_type("Scale", 30)
        refined = datatype_binding(
            9,
            2,
            Definition(
                kind="Structure",
                fields=(StructureField(name="Temp", data_type=node_id(30)),),
            ),
        )
        refinement = refinement_object(
            "MyRefinement", 2, refs=(std_ref(19815, node_id(20)),)
        )

        # The same DataType passes...
        same = make_variable("Temp", 20, data_type=node_id(30))
        report = validate_model(build_model([refinement, same, refined, field_type]))
        assert not any(
            f.code.startswith("REFINEMENT_FIELD")
            for f in (*report.errors, *report.indeterminate)
        )

        # ...a declared subtype passes (tri-state walk over HasSubtype)...
        derived = make_data_type("Derived", 31, refs=(has_subtype_to(node_id(30)),))
        subtyped = make_variable("Temp", 20, data_type=node_id(31))
        report = validate_model(
            build_model([refinement, subtyped, refined, field_type, derived])
        )
        assert not any(
            f.code.startswith("REFINEMENT_FIELD")
            for f in (*report.errors, *report.indeterminate)
        )

        # ...anything else is an error...
        unrelated = make_variable("Temp", 20, data_type=node_id(32))
        unrelated_type = make_data_type("Other", 32)
        report = validate_model(
            build_model([refinement, unrelated, refined, field_type, unrelated_type])
        )
        assert any(f.code == "REFINEMENT_FIELD_DATATYPE_MISMATCH" for f in report.errors)

        # ...and an unfinished lineage is INDETERMINATE, never a silent pass.
        broken = make_data_type("Broken", 33, refs=(has_subtype_to(node_id(999)),))
        dangling = make_variable("Temp", 20, data_type=node_id(33))
        report = validate_model(
            build_model([refinement, dangling, refined, field_type, broken])
        )
        assert any(
            f.code == "REFINEMENT_FIELDS_INDETERMINATE" for f in report.indeterminate
        )

        # A target without a DataType cannot be compared either.
        bare = make_variable("Temp", 20)
        report = validate_model(build_model([refinement, bare, refined, field_type]))
        assert any(
            f.code == "REFINEMENT_FIELDS_INDETERMINATE" for f in report.indeterminate
        )

    def test_field_value_rank_and_array_dimensions_must_match(self) -> None:
        field_type = make_data_type("Scale", 30)
        refinement = refinement_object(
            "MyRefinement", 2, refs=(std_ref(19815, node_id(20)),)
        )

        def bound(field: StructureField) -> UADataType:
            return datatype_binding(
                9, 2, Definition(kind="Structure", fields=(field,))
            )

        ranked = bound(
            StructureField(
                name="Temp",
                data_type=node_id(30),
                metadata=FieldMetadata(value_rank=2, array_dimensions=("2", "3")),
            )
        )
        # ValueRank and every declared dimension must match...
        matching = replace(
            make_variable("Temp", 20, data_type=node_id(30)),
            value_rank=2,
            array_dimensions=("2", "3"),
        )
        report = validate_model(build_model([refinement, matching, ranked, field_type]))
        assert not any(
            f.code.startswith("REFINEMENT_FIELD")
            for f in (*report.errors, *report.indeterminate)
        )

        # ...a scalar Variable does not match a rank-2 field...
        scalar = make_variable("Temp", 20, data_type=node_id(30))
        report = validate_model(build_model([refinement, scalar, ranked, field_type]))
        assert any(
            f.code == "REFINEMENT_FIELD_VALUE_RANK_MISMATCH" for f in report.errors
        )

        # ...and neither does a different shape of the same rank.
        reshaped = replace(
            make_variable("Temp", 20, data_type=node_id(30)),
            value_rank=2,
            array_dimensions=("4", "5"),
        )
        report = validate_model(build_model([refinement, reshaped, ranked, field_type]))
        assert any(
            f.code == "REFINEMENT_FIELD_ARRAY_DIMENSIONS_MISMATCH"
            for f in report.errors
        )

        # A field without ArrayDimensions leaves the Variable's dimensions free.
        free = bound(
            StructureField(
                name="Temp",
                data_type=node_id(30),
                metadata=FieldMetadata(value_rank=2),
            )
        )
        report = validate_model(build_model([refinement, matching, free, field_type]))
        assert not any(
            f.code == "REFINEMENT_FIELD_ARRAY_DIMENSIONS_MISMATCH" for f in report.errors
        )

        # The matching is exact: the XML wildcard rank -2 is no wildcard here.
        wildcard = bound(
            StructureField(
                name="Temp",
                data_type=node_id(30),
                metadata=FieldMetadata(value_rank=-2),
            )
        )
        report = validate_model(build_model([refinement, scalar, wildcard, field_type]))
        assert any(
            f.code == "REFINEMENT_FIELD_VALUE_RANK_MISMATCH" for f in report.errors
        )

    def test_mandatory_and_disabled_rules_apply_to_optional_fields_only(self) -> None:
        field_type = make_data_type("Scale", 30)
        field_var = make_variable("Temp", 20, data_type=node_id(30))
        optional = datatype_binding(
            9,
            2,
            Definition(
                kind="Structure",
                fields=(
                    StructureField(name="Temp", data_type=node_id(30), is_optional=True),
                ),
            ),
        )
        required = datatype_binding(
            9,
            2,
            Definition(
                kind="Structure",
                fields=(StructureField(name="Temp", data_type=node_id(30)),),
            ),
        )
        mandatory_refinement = refinement_object(
            "MyRefinement", 2, refs=(std_ref(19816, node_id(20)),)
        )
        disabled_refinement = refinement_object(
            "MyRefinement", 2, refs=(std_ref(19817, node_id(20)),)
        )

        # §7.26: SetMandatory is clean on an optional field...
        report = validate_model(
            build_model([mandatory_refinement, field_var, optional, field_type])
        )
        assert not any(
            f.code == "REFINEMENT_MANDATORY_FIELD_NOT_OPTIONAL" for f in report.errors
        )

        # ...and an error on a required one.
        report = validate_model(
            build_model([mandatory_refinement, field_var, required, field_type])
        )
        assert any(
            f.code == "REFINEMENT_MANDATORY_FIELD_NOT_OPTIONAL" for f in report.errors
        )

        # §7.27: IsDisabledOptionalField follows the same optionality rule.
        report = validate_model(
            build_model([disabled_refinement, field_var, required, field_type])
        )
        assert any(
            f.code == "REFINEMENT_DISABLED_FIELD_NOT_OPTIONAL" for f in report.errors
        )
        report = validate_model(
            build_model([disabled_refinement, field_var, optional, field_type])
        )
        assert not any(
            f.code == "REFINEMENT_DISABLED_FIELD_NOT_OPTIONAL" for f in report.errors
        )

        # §7.26 on a union: no alternative may be made mandatory at all.
        union = datatype_binding(
            9,
            2,
            Definition(
                kind="Union",
                union_alternatives=(
                    UnionAlternative(name="Alt", data_type=node_id(30)),
                ),
            ),
        )
        report = validate_model(
            build_model([mandatory_refinement, field_var, union, field_type])
        )
        assert any(
            f.code == "REFINEMENT_MANDATORY_ON_UNION_FORBIDDEN" for f in report.errors
        )

    def test_binding_evidence_decides_how_a_source_is_judged(self) -> None:
        field_type = make_data_type("Scale", 30)
        field_var = make_variable("Temp", 20, data_type=node_id(30))

        # A type declaration (ObjectType source) without a binding carries no
        # refined DataType — the pinned official corpus writes its template
        # declarations this way — and stays an unjudged skip.
        declaration = replace(
            make_object_type("VendorRefinement", 3),
            references=(std_ref(19815, node_id(20)),),
        )
        report = validate_model(build_model([declaration, field_var, field_type]))
        assert not any(
            f.code.startswith("REFINEMENT_FIELDS")
            for f in (*report.errors, *report.indeterminate)
        )

        # An instance (Object) source without a binding cannot be matched.
        instance = refinement_object(
            "MyRefinement", 2, refs=(std_ref(19815, node_id(20)),)
        )
        report = validate_model(build_model([instance, field_var, field_type]))
        assert any(
            f.code == "REFINEMENT_FIELDS_INDETERMINATE" for f in report.indeterminate
        )

        # §7.29 has its own indeterminate code for the same missing evidence.
        restriction = refinement_object(
            "MyRestriction", 2, 19822, refs=(std_ref(19819, node_id(20)),)
        )
        report = validate_model(build_model([restriction, field_var, field_type]))
        assert any(
            f.code == "REFINEMENT_SUBTYPE_INDETERMINATE" for f in report.indeterminate
        )

    def test_missing_structure_evidence_is_indeterminate(self) -> None:
        field_type = make_data_type("Scale", 30)
        refinement = refinement_object(
            "MyRefinement", 2, refs=(std_ref(19815, node_id(20)),)
        )
        field_var = make_variable("Temp", 20, data_type=node_id(30))

        # A refined DataType without a DataTypeDefinition carries no fields...
        definitionless = make_data_type(
            "Base", 9, refs=(std_ref(19846, node_id(2)),)
        )
        report = validate_model(
            build_model([refinement, field_var, definitionless, field_type])
        )
        assert any(
            f.code == "REFINEMENT_FIELDS_INDETERMINATE" for f in report.indeterminate
        )

        # ...nor does a kind outside Structure/Union — the message names it.
        enum_bound = make_data_type(
            "Base",
            9,
            refs=(std_ref(19846, node_id(2)),),
            definition=Definition(
                kind="Enum", enum_values=(EnumValue(name="On", value=0),)
            ),
        )
        report = validate_model(
            build_model([refinement, field_var, enum_bound, field_type])
        )
        indeterminate = [
            f
            for f in report.indeterminate
            if f.code == "REFINEMENT_FIELDS_INDETERMINATE"
        ]
        assert indeterminate
        assert "Enum" in indeterminate[0].message

    def test_structured_component_matches_inherited_structure_fields(self) -> None:
        # Part 3 structure subtyping: a Structure's effective field set includes
        # the fields its HasSubtype bases declare (the value check collects them
        # the same way), so a component may expose an inherited field.
        field_type = make_data_type("Scale", 30)
        base = make_data_type(
            "ResultMeta",
            9,
            definition=Definition(
                kind="Structure",
                fields=(StructureField(name="ResultId", data_type=node_id(30)),),
            ),
        )
        subtype = make_data_type(
            "JoiningMeta",
            11,
            refs=(has_subtype_to(node_id(9)),),
            definition=Definition(
                kind="Structure",
                fields=(StructureField(name="SequenceNumber", data_type=node_id(30)),),
            ),
        )

        def source() -> UAVariable:
            return make_variable(
                "Reading", 1, data_type=node_id(11), refs=(std_ref(24136, node_id(20)),)
            )

        # The inherited field passes...
        inherited = make_variable("ResultId", 20, data_type=node_id(30))
        report = validate_model(
            build_model([source(), inherited, base, subtype, field_type])
        )
        assert not any(
            f.code == "HASSTRUCTUREDCOMPONENT_FIELD_MISMATCH" for f in report.errors
        )

        # ...as does the subtype's own field...
        own = make_variable("SequenceNumber", 21, data_type=node_id(30))
        report = validate_model(
            build_model([source(), own, base, subtype, field_type])
        )
        assert not any(
            f.code == "HASSTRUCTUREDCOMPONENT_FIELD_MISMATCH" for f in report.errors
        )

        # ...while a name outside the effective field set stays an error.
        unknown = make_variable("Pressure", 20, data_type=node_id(30))
        report = validate_model(
            build_model([source(), unknown, base, subtype, field_type])
        )
        assert any(
            f.code == "HASSTRUCTUREDCOMPONENT_FIELD_MISMATCH" for f in report.errors
        )

    def test_structured_component_external_base_is_indeterminate(self) -> None:
        # The base lineage is undecidable when the base lives in a namespace the
        # document does not ship: INDETERMINATE, never a guessed mismatch.
        field_type = make_data_type("Scale", 30)
        subtype = make_data_type(
            "JoiningMeta",
            11,
            refs=(has_subtype_to(node_id(999, VENDOR_NS)),),
            definition=Definition(
                kind="Structure",
                fields=(StructureField(name="Extra", data_type=node_id(30)),),
            ),
        )
        source = make_variable(
            "Reading", 1, data_type=node_id(11), refs=(std_ref(24136, node_id(20)),)
        )
        inherited = make_variable("ResultId", 20, data_type=node_id(30))
        report = validate_model(
            build_model([source, inherited, subtype, field_type]),
            frozenset({VENDOR_NS}),
        )
        assert any(
            f.code == "HASSTRUCTUREDCOMPONENT_INDETERMINATE" for f in report.indeterminate
        )
        assert not any(
            f.code == "HASSTRUCTUREDCOMPONENT_FIELD_MISMATCH" for f in report.errors
        )

    def test_structured_component_standard_space_base_contributes_no_fields(self) -> None:
        # A namespace-zero base the document does not ship is the standard
        # space: the Structure/BaseDataType roots carry no fields, so the
        # certain field set is the DataType's own and a name outside it stays
        # an error — a documented limitation for subtypes of fielded standard
        # structures validated without the core nodeset.
        field_type = make_data_type("Scale", 30)
        subtype = make_data_type(
            "Endpoint",
            11,
            refs=(has_subtype_to(node_id(22)),),
            definition=Definition(
                kind="Structure",
                fields=(StructureField(name="Extra", data_type=node_id(30)),),
            ),
        )
        source = make_variable(
            "Reading", 1, data_type=node_id(11), refs=(std_ref(24136, node_id(20)),)
        )

        own = make_variable("Extra", 20, data_type=node_id(30))
        report = validate_model(build_model([source, own, subtype, field_type]))
        assert not any(
            f.code == "HASSTRUCTUREDCOMPONENT_FIELD_MISMATCH" for f in report.errors
        )

        unknown = make_variable("ResultId", 20, data_type=node_id(30))
        report = validate_model(build_model([source, unknown, subtype, field_type]))
        assert any(
            f.code == "HASSTRUCTUREDCOMPONENT_FIELD_MISMATCH" for f in report.errors
        )

    def test_refinement_fields_match_inherited_structure_fields(self) -> None:
        # The same inheritance rule governs the §7.25 field matching: the bound
        # DataType's effective field set includes its bases' fields.
        field_type = make_data_type("Scale", 30)
        base = make_data_type(
            "ResultMeta",
            9,
            definition=Definition(
                kind="Structure",
                fields=(StructureField(name="ResultId", data_type=node_id(30)),),
            ),
        )
        bound = make_data_type(
            "JoiningMeta",
            11,
            refs=(std_ref(19846, node_id(2)), has_subtype_to(node_id(9))),
            definition=Definition(
                kind="Structure",
                fields=(StructureField(name="SequenceNumber", data_type=node_id(30)),),
            ),
        )
        refinement = refinement_object(
            "MyRefinement", 2, refs=(std_ref(19815, node_id(20)),)
        )

        inherited = make_variable("ResultId", 20, data_type=node_id(30))
        report = validate_model(
            build_model([refinement, inherited, bound, base, field_type])
        )
        assert not any(
            f.code.startswith("REFINEMENT_FIELD")
            for f in (*report.errors, *report.indeterminate)
        )

        unknown = make_variable("Pressure", 20, data_type=node_id(30))
        report = validate_model(
            build_model([refinement, unknown, bound, base, field_type])
        )
        assert any(f.code == "REFINEMENT_FIELD_NAME_MISMATCH" for f in report.errors)

    def test_refinement_fields_external_base_is_indeterminate(self) -> None:
        # An unresolvable base lineage is missing evidence, not a name mismatch:
        # the field target stays INDETERMINATE.
        field_type = make_data_type("Scale", 30)
        bound = make_data_type(
            "JoiningMeta",
            11,
            refs=(std_ref(19846, node_id(2)), has_subtype_to(node_id(999, VENDOR_NS))),
            definition=Definition(
                kind="Structure",
                fields=(StructureField(name="SequenceNumber", data_type=node_id(30)),),
            ),
        )
        refinement = refinement_object(
            "MyRefinement", 2, refs=(std_ref(19815, node_id(20)),)
        )
        field_var = make_variable("ResultId", 20, data_type=node_id(30))
        report = validate_model(
            build_model([refinement, field_var, bound, field_type]),
            frozenset({VENDOR_NS}),
        )
        assert any(
            f.code == "REFINEMENT_FIELDS_INDETERMINATE" for f in report.indeterminate
        )
        assert not any(
            f.code == "REFINEMENT_FIELD_NAME_MISMATCH" for f in report.errors
        )

    def test_subtype_restriction_matches_the_bound_datatype(self) -> None:
        field_type = make_data_type("Scale", 30)
        bound = datatype_binding(9, 2)
        restriction = refinement_object(
            "MyRestriction", 2, 19822, refs=(std_ref(19819, node_id(20)),)
        )

        # §7.29/§5.8.6.1: the target's DataType is the bound DataType or a
        # subtype of it...
        same = make_variable("<Allowed>", 20, data_type=node_id(9))
        report = validate_model(build_model([restriction, same, bound, field_type]))
        assert not any(
            f.code.startswith("REFINEMENT_SUBTYPE")
            for f in (*report.errors, *report.indeterminate)
        )
        derived = make_data_type("Derived", 31, refs=(has_subtype_to(node_id(9)),))
        subtyped = make_variable("<Allowed>", 20, data_type=node_id(31))
        report = validate_model(
            build_model([restriction, subtyped, bound, field_type, derived])
        )
        assert not any(
            f.code.startswith("REFINEMENT_SUBTYPE")
            for f in (*report.errors, *report.indeterminate)
        )

        # ...anything else is an error...
        unrelated = make_variable("<Allowed>", 20, data_type=node_id(32))
        unrelated_type = make_data_type("Other", 32)
        report = validate_model(
            build_model([restriction, unrelated, bound, field_type, unrelated_type])
        )
        assert any(
            f.code == "REFINEMENT_SUBTYPE_DATATYPE_MISMATCH" for f in report.errors
        )

        # ...and missing evidence is INDETERMINATE.
        bare = make_variable("<Allowed>", 20)
        report = validate_model(build_model([restriction, bare, bound, field_type]))
        assert any(
            f.code == "REFINEMENT_SUBTYPE_INDETERMINATE" for f in report.indeterminate
        )
        broken = make_data_type("Broken", 33, refs=(has_subtype_to(node_id(999)),))
        dangling = make_variable("<Allowed>", 20, data_type=node_id(33))
        report = validate_model(
            build_model([restriction, dangling, bound, field_type, broken])
        )
        assert any(
            f.code == "REFINEMENT_SUBTYPE_INDETERMINATE" for f in report.indeterminate
        )

    def test_structured_component_scalar_exposure(self) -> None:
        # §7.22.1: a scalar source exposes its structure fields — the
        # component's BrowseName is the field name, its DataType and ValueRank
        # equal the field's.
        field_type = make_data_type("Scale", 30)
        structure = make_data_type(
            "Reading",
            9,
            definition=Definition(
                kind="Structure",
                fields=(StructureField(name="Temp", data_type=node_id(30)),),
            ),
        )

        def source() -> UAVariable:
            return make_variable(
                "Reading", 1, data_type=node_id(9), refs=(std_ref(24136, node_id(20)),)
            )

        good = make_variable("Temp", 20, data_type=node_id(30))
        report = validate_model(build_model([source(), good, structure, field_type]))
        assert not any(
            f.code.startswith("HASSTRUCTUREDCOMPONENT")
            for f in (*report.errors, *report.indeterminate)
        )

        # A name outside the structure is an error...
        unknown = make_variable("Pressure", 20, data_type=node_id(30))
        report = validate_model(build_model([source(), unknown, structure, field_type]))
        assert any(
            f.code == "HASSTRUCTUREDCOMPONENT_FIELD_MISMATCH" for f in report.errors
        )

        # ...so is a DataType that differs from the field's...
        wrong_type = make_variable("Temp", 20, data_type=node_id(32))
        unrelated = make_data_type("Other", 32)
        report = validate_model(
            build_model([source(), wrong_type, structure, field_type, unrelated])
        )
        assert any(
            f.code == "HASSTRUCTUREDCOMPONENT_FIELD_MISMATCH" for f in report.errors
        )

        # ...or a ValueRank that differs from the field's.
        wrong_rank = replace(
            make_variable("Temp", 20, data_type=node_id(30)), value_rank=1
        )
        report = validate_model(build_model([source(), wrong_rank, structure, field_type]))
        assert any(
            f.code == "HASSTRUCTUREDCOMPONENT_FIELD_MISMATCH" for f in report.errors
        )

        # Missing evidence is INDETERMINATE: a target without a DataType, a
        # source without one, and ranks the clause does not distinguish.
        bare = make_variable("Temp", 20)
        report = validate_model(build_model([source(), bare, structure, field_type]))
        assert any(
            f.code == "HASSTRUCTUREDCOMPONENT_INDETERMINATE"
            for f in report.indeterminate
        )
        typeless = replace(
            make_variable("Reading", 1),
            references=(std_ref(24136, node_id(20)),),
        )
        report = validate_model(build_model([typeless, good, structure, field_type]))
        assert any(
            f.code == "HASSTRUCTUREDCOMPONENT_INDETERMINATE"
            for f in report.indeterminate
        )
        enum_source = replace(
            make_variable("Reading", 1, data_type=node_id(40)),
            references=(std_ref(24136, node_id(20)),),
        )
        enum_type = make_data_type(
            "State",
            40,
            definition=Definition(
                kind="Enum", enum_values=(EnumValue(name="On", value=0),)
            ),
        )
        report = validate_model(build_model([enum_source, good, enum_type, field_type]))
        assert any(
            f.code == "HASSTRUCTUREDCOMPONENT_INDETERMINATE"
            for f in report.indeterminate
        )
        for rank in (0, -3):
            odd_rank = replace(
                make_variable("Reading", 1, data_type=node_id(9)),
                value_rank=rank,
                references=(std_ref(24136, node_id(20)),),
            )
            report = validate_model(
                build_model([odd_rank, good, structure, field_type])
            )
            assert any(
                f.code == "HASSTRUCTUREDCOMPONENT_INDETERMINATE"
                for f in report.indeterminate
            ), f"ValueRank {rank} should stay indeterminate"

    def test_structured_component_array_exposure(self) -> None:
        # §7.22.2: an array source exposes its entries as <Source>[dim]…
        # subvariables, one bracket group per declared dimension.
        def array_source() -> UAVariable:
            return replace(
                make_variable("Comp", 1, refs=(std_ref(24136, node_id(20)),)),
                value_rank=2,
                array_dimensions=("3", "2"),
            )

        for target_name in ("Comp[0][1]", "Comp[2][0]"):
            target = make_variable(target_name, 20)
            report = validate_model(build_model([array_source(), target]))
            assert not any(
                f.code == "HASSTRUCTUREDCOMPONENT_FIELD_MISMATCH"
                for f in report.errors
            ), f"{target_name} should be a valid array-entry name"

        for target_name in ("Comp[0]", "Comp[0][1][2]", "Other[0][1]", "Comp"):
            target = make_variable(target_name, 20)
            report = validate_model(build_model([array_source(), target]))
            assert any(
                f.code == "HASSTRUCTUREDCOMPONENT_FIELD_MISMATCH"
                for f in report.errors
            ), f"{target_name} should not be a valid array-entry name"


class TestEventSourceConstraints:
    def test_event_source_source_class_rules(self) -> None:
        # §7.17/§7.18: only Object/View sources with SubscribeToEvents may
        # source the family; anything else is a class mismatch.
        variable_source = make_variable("VarSource", 1, refs=(std_ref(36, node_id(2)),))
        report = validate_model(build_model([variable_source, make_object("Event", 2)]))
        assert any(
            f.code == "HASEVENTSOURCE_SOURCE_CLASS_MISMATCH" and "Variable" in f.message
            for f in report.errors
        )

        method_source = make_method("MethodSource", 3, refs=(std_ref(48, node_id(2)),))
        report = validate_model(build_model([method_source, make_object("Event", 2)]))
        assert any(f.code == "HASNOTIFIER_SOURCE_CLASS_MISMATCH" for f in report.errors)

        subscribed = notifier_object("Notifier", 1, refs=(std_ref(36, node_id(2)),))
        report = validate_model(build_model([subscribed, make_object("Event", 2)]))
        assert not any(
            f.code.startswith("HASEVENTSOURCE")
            or f.code.startswith("OBJECT_EVENT")
            for f in report.errors
        )

        # HasNotifier inherits the §7.17 source rule; its Object target rule
        # stays owned by the same arm.
        subscribed_notifier = notifier_object(
            "Notifier", 1, refs=(std_ref(48, node_id(2)),)
        )
        subscribing_target = replace(
            make_object("Sink", 2), attributes={"EventNotifier": "1"}
        )
        report = validate_model(
            build_model([subscribed_notifier, subscribing_target])
        )
        assert not any(
            f.code.startswith("HASNOTIFIER") or f.code.startswith("OBJECT_EVENT")
            for f in report.errors
        )

    def test_event_source_objecttype_instance_declaration_exception(self) -> None:
        # §7.17: an ObjectType is not a source of Event Subscriptions; it may
        # source HasEventSource only toward an InstanceDeclaration it contains.
        declaration = replace(
            make_variable("<Decl>", 2),
            references=(
                Reference(
                    target=node_id(1),
                    reference_type=node_id(47),
                    type_name="HasComponent",
                    is_forward=False,
                ),
            ),
        )
        declaring = replace(
            make_object_type("DeclaringType", 1),
            references=(std_ref(36, node_id(2)),),
        )
        report = validate_model(build_model([declaring, declaration]))
        assert not any(
            f.code == "HASEVENTSOURCE_SOURCE_CLASS_MISMATCH" for f in report.errors
        )

        # The declaration edge may also be written from the ancestor side.
        declaration_fwd = make_variable("<Decl>", 2)
        declaring_fwd = replace(
            make_object_type("DeclaringType", 1),
            references=(
                Reference(
                    target=node_id(2),
                    reference_type=node_id(47),
                    type_name="HasComponent",
                ),
                std_ref(36, node_id(2)),
            ),
        )
        report = validate_model(build_model([declaring_fwd, declaration_fwd]))
        assert not any(
            f.code == "HASEVENTSOURCE_SOURCE_CLASS_MISMATCH" for f in report.errors
        )

        # A declaration under a different type does not satisfy the exception.
        stray_declaration = replace(
            make_variable("<Decl>", 2),
            references=(
                Reference(
                    target=node_id(4),
                    reference_type=node_id(47),
                    type_name="HasComponent",
                    is_forward=False,
                ),
            ),
        )
        declaring_stray = make_object_type(
            "DeclaringType", 1, refs=(std_ref(36, node_id(2)),)
        )
        report = validate_model(
            build_model([declaring_stray, stray_declaration, make_object_type("OtherType", 4)])
        )
        assert any(
            f.code == "HASEVENTSOURCE_SOURCE_CLASS_MISMATCH" for f in report.errors
        )

        # A dangling target stays with the reference checks instead of
        # guessing the exception.
        dangling = make_object_type("DeclaringType", 1, refs=(std_ref(36, node_id(99)),))
        report = validate_model(build_model([dangling]))
        assert any(f.code == "REF_TARGET_MISSING" for f in report.errors)
        assert not any(
            f.code == "HASEVENTSOURCE_SOURCE_CLASS_MISMATCH" for f in report.errors
        )

        # §7.18 does not repeat the exception: an ObjectType may not source
        # HasNotifier either.
        notifier_type = make_object_type(
            "NotifierType", 1, refs=(std_ref(48, node_id(2)),)
        )
        report = validate_model(build_model([notifier_type, declaration]))
        assert any(f.code == "HASNOTIFIER_SOURCE_CLASS_MISMATCH" for f in report.errors)

    def test_event_notifier_bit_reported_once_per_source_and_family(self) -> None:
        # The SubscribeToEvents bit is a node attribute: one finding per source
        # node and family member, even when the same edge is written from both
        # ends.
        event = make_object("Event", 2)
        plain = make_object("Plain", 1, refs=(std_ref(36, node_id(2)),))
        event_with_reverse = replace(
            event,
            references=(
                Reference(
                    target=node_id(1),
                    reference_type=node_id(36),
                    type_name="HasEventSource",
                    is_forward=False,
                ),
            ),
        )
        report = validate_model(build_model([plain, event_with_reverse]))
        required = [
            f
            for f in report.errors
            if f.code == "OBJECT_EVENT_NOTIFIER_REQUIRED" and "Plain" in f.message
        ]
        assert len(required) == 1

        # Two family members from one source report one finding each.
        both = make_object(
            "Plain", 1, refs=(std_ref(36, node_id(2)), std_ref(48, node_id(2)))
        )
        report = validate_model(build_model([both, make_object("Event", 2)]))
        required = [
            f
            for f in report.errors
            if f.code == "OBJECT_EVENT_NOTIFIER_REQUIRED" and "Plain" in f.message
        ]
        assert len(required) == 2

    def test_event_source_cycle_detection(self) -> None:
        # §7.17: following HasEventSource or its subtypes must never return to
        # the starting node.
        a = notifier_object("A", 1, refs=(std_ref(36, node_id(2)),))
        b = notifier_object("B", 2, refs=(std_ref(36, node_id(1)),))
        report = validate_model(build_model([a, b]))
        cycles = [f for f in report.errors if f.code == "HASEVENTSOURCE_CYCLE"]
        assert len(cycles) == 1
        assert "i=1" in cycles[0].message and "i=2" in cycles[0].message

        # HasNotifier is a subtype of HasEventSource (§7.18): its edges join
        # the same graph.
        a = notifier_object("A", 1, refs=(std_ref(48, node_id(2)),))
        b = notifier_object("B", 2, refs=(std_ref(36, node_id(3)),))
        c = notifier_object("C", 3, refs=(std_ref(36, node_id(1)),))
        report = validate_model(build_model([a, b, c]))
        assert any(f.code == "HASEVENTSOURCE_CYCLE" for f in report.errors)

        # Name-only standard references resolve through the name table.
        named_a = notifier_object(
            "A",
            1,
            refs=(
                Reference(
                    target=node_id(2), reference_type=None, type_name="HasEventSource"
                ),
            ),
        )
        named_b = notifier_object(
            "B",
            2,
            refs=(
                Reference(
                    target=node_id(1), reference_type=None, type_name="HasEventSource"
                ),
            ),
        )
        report = validate_model(build_model([named_a, named_b]))
        assert any(f.code == "HASEVENTSOURCE_CYCLE" for f in report.errors)

        # The same logical edge written from both ends still loops — and is
        # still one cycle.
        a = notifier_object("A", 1, refs=(std_ref(36, node_id(2)),))
        b = notifier_object(
            "B",
            2,
            refs=(
                std_ref(36, node_id(1)),
                Reference(
                    target=node_id(1),
                    reference_type=node_id(36),
                    type_name="HasEventSource",
                    is_forward=False,
                ),
            ),
        )
        report = validate_model(build_model([a, b]))
        cycles = [f for f in report.errors if f.code == "HASEVENTSOURCE_CYCLE"]
        assert len(cycles) == 1

        # Several paths to one node are permitted — only returning to the
        # starting node is forbidden.
        a = notifier_object(
            "A", 1, refs=(std_ref(36, node_id(2)), std_ref(36, node_id(3)))
        )
        b = notifier_object("B", 2, refs=(std_ref(36, node_id(4)),))
        c = notifier_object("C", 3, refs=(std_ref(36, node_id(4)),))
        d = notifier_object("D", 4)
        report = validate_model(build_model([a, b, c, d]))
        assert not any(f.code == "HASEVENTSOURCE_CYCLE" for f in report.errors)

        # A self-loop returns to its own starting node.
        a = notifier_object("A", 1, refs=(std_ref(36, node_id(1)),))
        report = validate_model(build_model([a]))
        assert any(f.code == "HASEVENTSOURCE_CYCLE" for f in report.errors)

        # A reference to a missing node cannot loop back.
        a = notifier_object("A", 1, refs=(std_ref(36, node_id(99)),))
        report = validate_model(build_model([a]))
        assert any(f.code == "REF_TARGET_MISSING" for f in report.errors)
        assert not any(f.code == "HASEVENTSOURCE_CYCLE" for f in report.errors)

        # A reversed edge whose source endpoint is missing stays with the
        # reference checks: neither the source rule nor the cycle graph guesses.
        holder = make_object(
            "Holder",
            1,
            refs=(
                Reference(
                    target=node_id(98),
                    reference_type=node_id(36),
                    type_name="HasEventSource",
                    is_forward=False,
                ),
            ),
        )
        report = validate_model(build_model([holder]))
        assert any(f.code == "REF_TARGET_MISSING" for f in report.errors)
        assert not any(
            f.code.startswith("HASEVENTSOURCE")
            or f.code.startswith("OBJECT_EVENT")
            for f in report.errors
        )

    def test_event_source_vendor_subtype_and_indeterminate(self) -> None:
        # A vendor ReferenceType declared as a HasEventSource subtype joins
        # the loop graph.
        vendor_link = make_reference_type("VendorEventLink", 90, refs=ref("HasSubtype", 36))
        a = notifier_object("A", 1, refs=(std_ref(90, node_id(2)),))
        b = notifier_object("B", 2, refs=(std_ref(36, node_id(1)),))
        report = validate_model(build_model([vendor_link, a, b]))
        assert any(f.code == "HASEVENTSOURCE_CYCLE" for f in report.errors)
        assert not any(
            f.code == "HASEVENTSOURCE_CYCLE_INDETERMINATE" for f in report.indeterminate
        )

        # One whose base walk cannot finish leaves the family verdict open:
        # INDETERMINATE instead of a silent pass.
        stray_link = make_reference_type("StrayLink", 91, refs=ref("HasSubtype", 999))
        a = notifier_object("A", 1, refs=(std_ref(91, node_id(2)),))
        b = notifier_object("B", 2, refs=(std_ref(36, node_id(1)),))
        report = validate_model(build_model([stray_link, a, b]))
        assert any(
            f.code == "HASEVENTSOURCE_CYCLE_INDETERMINATE" for f in report.indeterminate
        )
        assert not any(f.code == "HASEVENTSOURCE_CYCLE" for f in report.errors)


class TestSubtypeConstraintInheritance:
    """§5.3.3.3(3): NodeClass constraints are inherited by declared subtypes."""

    def test_vendor_subtype_of_has_component_inherits_rules(self) -> None:
        vendor = vendor_reference_type("VendorComponent", 9001, ref("HasSubtype", 47))
        vendor_ref = Reference(reference_type=node_id(9001, VENDOR_NS), target=node_id(2))

        # An ObjectType target violates the inherited HasComponent target rule.
        holder = replace(make_object("Src", 1), references=(vendor_ref,))
        report = validate_model(build_model([vendor, holder, make_object_type("Tgt", 2)]))
        assert any(f.code == "HASCOMPONENT_TARGET_CLASS_MISMATCH" for f in report.errors)

        # A Method source toward a Variable target violates the source rule.
        holder = replace(make_method("Meth", 1), references=(vendor_ref,))
        report = validate_model(build_model([vendor, holder, make_variable("V", 2)]))
        assert any(f.code == "HASCOMPONENT_SOURCE_CLASS_MISMATCH" for f in report.errors)

        # Compliant use stays clean.
        holder = replace(make_object("Src", 1), references=(vendor_ref,))
        report = validate_model(build_model([vendor, holder, make_object("Tgt", 2)]))
        assert not any(f.code.startswith("HASCOMPONENT") for f in report.errors)

    def test_vendor_subtype_of_event_source_family_inherits_rules(self) -> None:
        event_link = vendor_reference_type("VendorEventLink", 9001, ref("HasSubtype", 36))
        notifier_link = vendor_reference_type(
            "VendorNotifierLink", 9002, ref("HasSubtype", 48)
        )
        event_ref = Reference(reference_type=node_id(9001, VENDOR_NS), target=node_id(2))
        notifier_ref = Reference(
            reference_type=node_id(9002, VENDOR_NS), target=node_id(2)
        )

        # A Variable source violates the inherited §7.17 source rule.
        holder = replace(make_variable("V", 1), references=(event_ref,))
        report = validate_model(build_model([event_link, holder, make_object("T", 2)]))
        assert any(
            f.code == "HASEVENTSOURCE_SOURCE_CLASS_MISMATCH" for f in report.errors
        )

        # A subscribed Object source is clean under either family member.
        holder = replace(
            notifier_object("Sub", 1), references=(event_ref, notifier_ref)
        )
        report = validate_model(
            build_model(
                [event_link, notifier_link, holder, notifier_object("T", 2)]
            )
        )
        assert not any(
            f.code.startswith("HASEVENTSOURCE")
            or f.code.startswith("HASNOTIFIER")
            or f.code.startswith("OBJECT_EVENT")
            for f in report.errors
        )

        # An unsubscribed Object source reports the notifier bit under the
        # vendor type's name.
        holder = replace(make_object("Plain", 1), references=(notifier_ref,))
        report = validate_model(build_model([notifier_link, holder, make_object("T", 2)]))
        required = [
            f
            for f in report.errors
            if f.code == "OBJECT_EVENT_NOTIFIER_REQUIRED"
            and "VendorNotifierLink" in f.message
        ]
        assert len(required) == 1

        # §7.18 does not repeat the ObjectType exception — and neither does its
        # inheritance: an ObjectType may not source a HasNotifier subtype.
        holder = replace(make_object_type("DeclType", 1), references=(notifier_ref,))
        report = validate_model(build_model([notifier_link, holder, make_object("T", 2)]))
        assert any(f.code == "HASNOTIFIER_SOURCE_CLASS_MISMATCH" for f in report.errors)

        # The HasEventSource exception IS inherited: an ObjectType may source
        # its subtype toward an InstanceDeclaration it contains.
        declaration = replace(
            make_variable("<Decl>", 2),
            references=(
                Reference(
                    target=node_id(1),
                    reference_type=node_id(47),
                    type_name="HasComponent",
                    is_forward=False,
                ),
            ),
        )
        holder = replace(make_object_type("DeclType", 1), references=(event_ref,))
        report = validate_model(build_model([event_link, holder, declaration]))
        assert not any(
            f.code == "HASEVENTSOURCE_SOURCE_CLASS_MISMATCH" for f in report.errors
        )

    def test_vendor_subtype_lineage_indeterminate(self) -> None:
        # A base outside namespace zero that the model does not declare leaves
        # the lineage open: INDETERMINATE instead of a silent pass.  (An
        # namespace-zero base is the standard space whether or not the document
        # declares it, mirroring _standard_reference_number.)
        stray = vendor_reference_type(
            "StrayLink",
            9001,
            (
                Reference(
                    target=node_id(999, VENDOR_NS),
                    type_name="HasSubtype",
                    is_forward=False,
                ),
            ),
        )
        stray_ref = Reference(reference_type=node_id(9001, VENDOR_NS), target=node_id(2))
        first = replace(make_object("A", 1), references=(stray_ref,))
        second = replace(make_object("B", 3), references=(stray_ref,))
        report = validate_model(build_model([stray, first, second, make_object("T", 2)]))
        indeterminate = [
            f
            for f in report.indeterminate
            if f.code == "SUBTYPE_CONSTRAINT_INDETERMINATE"
        ]
        # Once per vendor type, not once per use.
        assert len(indeterminate) == 1
        assert not any(f.code.endswith("_CLASS_MISMATCH") for f in report.errors)

    def test_vendor_subtype_without_policed_ancestor_is_not_policed(self) -> None:
        # HierarchicalReferences (i=33) carries no §7 matrix arm of its own,
        # but the hierarchical classification itself is inherited: a self-loop
        # through a subtype still trips §7.3.  The standard chain is declared
        # so the lineage walks finish.
        references_root = make_reference_type("References", 31)
        hierarchical = make_reference_type(
            "HierarchicalReferences", 33, ref("HasSubtype", 31)
        )
        hier = vendor_reference_type("VendorHier", 9001, ref("HasSubtype", 33))
        holder = replace(
            make_object("A", 1),
            references=(
                Reference(reference_type=node_id(9001, VENDOR_NS), target=node_id(1)),
            ),
        )
        report = validate_model(
            build_model([references_root, hierarchical, hier, holder])
        )
        assert any(f.code == "HIERARCHICAL_SELF_REFERENCE" for f in report.errors)
        assert not any(
            f.code.endswith("_CLASS_MISMATCH") or "INDETERMINATE" in f.code
            for f in report.errors + report.indeterminate
        )

        # A vendor type whose chain ends without reaching namespace zero is an
        # invalid hierarchy owned by the ReferenceType checks — the matrix does
        # not guess a rule for it.
        rootless = vendor_reference_type("Rootless", 9002)
        holder = replace(
            make_object("A", 1),
            references=(
                Reference(reference_type=node_id(9002, VENDOR_NS), target=node_id(2)),
            ),
        )
        report = validate_model(build_model([rootless, holder, make_object("B", 2)]))
        assert any(f.code == "REFTYPE_SUPERTYPE_MISSING" for f in report.errors)
        assert not any(f.code.endswith("_CLASS_MISMATCH") for f in report.errors)

        # A name-only reference to an unknown vendor name stays unguessed.
        holder = replace(
            make_object("A", 1),
            references=(
                Reference(
                    reference_type=None, type_name="TotallyVendor", target=node_id(2)
                ),
            ),
        )
        report = validate_model(build_model([holder, make_object("B", 2)]))
        assert not any(
            f.code.endswith("_CLASS_MISMATCH")
            or f.code == "SUBTYPE_CONSTRAINT_INDETERMINATE"
            for f in report.errors + report.indeterminate
        )

    def test_vendor_subtype_of_refinement_family_inherits_rules(self) -> None:
        # §5.3.3.3(3): a vendor subtype of UsesDataTypeRefinement is policed
        # through the family's source rule.
        vendor = vendor_reference_type("VendorRefinement", 9001, ref("HasSubtype", 19814))
        vendor_ref = Reference(
            reference_type=node_id(9001, VENDOR_NS), target=node_id(2)
        )

        # An Object source violates the family's Variable-source rule.
        holder = replace(make_object("Src", 1), references=(vendor_ref,))
        report = validate_model(build_model([vendor, holder, make_object("Tgt", 2)]))
        assert any(f.code == "REFINEMENT_SOURCE_CLASS_MISMATCH" for f in report.errors)

        # The vendor subtype shares the family's "at most one" cardinality.
        # Distinct targets: two edges toward the same node deduplicate as one
        # logical edge written from both ends.
        holder = replace(
            make_variable("Src", 1),
            references=(
                std_ref(19814, node_id(2)),
                Reference(
                    reference_type=node_id(9001, VENDOR_NS), target=node_id(3)
                ),
            ),
        )
        report = validate_model(
            build_model(
                [vendor, holder, make_object("T2", 2), make_object("T3", 3)]
            )
        )
        assert any(
            f.code == "REFINEMENT_SOURCE_CARDINALITY_EXCEEDED" for f in report.errors
        )

    def test_vendor_subtype_of_has_property_inherits_target_rule(self) -> None:
        # §5.3.3.2 + §5.3.3.3(3): the Variable-target rule follows HasProperty
        # into its declared subtypes.
        vendor = vendor_reference_type("VendorProperty", 9001, ref("HasSubtype", 46))
        holder = replace(
            make_object("Owner", 1),
            references=(
                Reference(reference_type=node_id(9001, VENDOR_NS), target=node_id(2)),
            ),
        )

        # An Object target violates the inherited rule.
        report = validate_model(build_model([vendor, holder, make_object("Tgt", 2)]))
        assert any(
            f.code == "HASPROPERTY_TARGET_CLASS_MISMATCH" for f in report.errors
        )

        # A Variable target is clean.
        report = validate_model(build_model([vendor, holder, make_variable("Tgt", 2)]))
        assert not any(
            f.code == "HASPROPERTY_TARGET_CLASS_MISMATCH" for f in report.errors
        )


class TestIndeterminateValueEvidence:
    """Unsupported Value/argument evidence stays visible as INDETERMINATE.

    One test per todo.md line-107 category: each unsupported shape must
    produce its named indeterminate finding instead of a silent pass.
    """

    def test_extension_object_without_encoding_relation_is_indeterminate(self) -> None:
        structure = make_data_type(
            "NoEncoding",
            20_020,
            refs=(
                Reference(
                    target=node_id(22), type_name="HasSubtype", is_forward=False
                ),
            ),
            definition=Definition(
                kind="Structure",
                name="NoEncoding",
                fields=(StructureField("X", node_id(6)),),
            ),
        )
        variable = replace(
            make_variable("Position", 1, data_type=node_id(20_020)),
            value_xml=(
                "<Value><ExtensionObject><TypeId><Identifier>i=20021</Identifier></TypeId>"
                "<Body><NoEncoding><X>42</X></NoEncoding></Body></ExtensionObject></Value>"
            ),
            value_identifiers=(("i=20021", node_id(20_021)),),
        )
        report = validate_model(
            build_model(
                [structure, make_data_type("Structure", 22), variable, make_data_type("Int32", 6)]
            )
        )
        assert any(
            f.code == "VALUE_EXTENSIONOBJECT_TYPEID_INDETERMINATE"
            for f in report.indeterminate
        )
        assert not any(f.code.startswith("VALUE_") for f in report.errors)

    def test_binary_and_missing_extension_object_bodies_are_indeterminate(self) -> None:
        structure = make_data_type(
            "Point",
            20_020,
            refs=(
                Reference(
                    target=node_id(22), type_name="HasSubtype", is_forward=False
                ),
                Reference(target=node_id(20_021), type_name="HasEncoding"),
            ),
            definition=Definition(
                kind="Structure",
                name="Point",
                fields=(StructureField("X", node_id(6)),),
            ),
        )
        encoding = replace(make_data_type("Point_DefaultXml", 20_021), is_encoding=True)
        base_nodes = [structure, make_data_type("Structure", 22), encoding, make_data_type("Int32", 6)]

        # A binary body is not decoded — the finding says so instead of passing.
        binary = replace(
            make_variable("Position", 1, data_type=node_id(20_020)),
            value_xml=(
                "<Value><ExtensionObject><TypeId><Identifier>i=20021</Identifier></TypeId>"
                "<Body><ByteString>YWJj</ByteString></Body></ExtensionObject></Value>"
            ),
            value_identifiers=(("i=20021", node_id(20_021)),),
        )
        report = validate_model(build_model([*base_nodes, binary]))
        assert any(
            f.code == "VALUE_STRUCTURE_ENCODING_INDETERMINATE"
            for f in report.indeterminate
        )
        assert not any(f.code.startswith("VALUE_") for f in report.errors)

        # An absent Body is undecidable for the same reason.
        missing = replace(
            make_variable("Position", 1, data_type=node_id(20_020)),
            value_xml=(
                "<Value><ExtensionObject><TypeId><Identifier>i=20021</Identifier></TypeId>"
                "</ExtensionObject></Value>"
            ),
            value_identifiers=(("i=20021", node_id(20_021)),),
        )
        report = validate_model(build_model([*base_nodes, missing]))
        assert any(
            f.code == "VALUE_STRUCTURE_ENCODING_INDETERMINATE"
            for f in report.indeterminate
        )
        assert not any(f.code.startswith("VALUE_") for f in report.errors)

    def test_unsupported_union_alternative_is_indeterminate(self) -> None:
        # The selected alternative uses an opaque (locally declared but
        # definition-less) DataType: neither scalar-encodable nor a Structure.
        opaque = make_data_type("Opaque", 20_050)
        union = make_data_type(
            "ValueUnion",
            20_040,
            refs=(
                Reference(
                    target=node_id(22), type_name="HasSubtype", is_forward=False
                ),
                Reference(target=node_id(20_041), type_name="HasEncoding"),
            ),
            definition=Definition(
                kind="Union",
                name="ValueUnion",
                union_alternatives=(UnionAlternative("Complex", node_id(20_050)),),
            ),
        )
        encoding = replace(make_data_type("ValueUnion_DefaultXml", 20_041), is_encoding=True)
        value = replace(
            make_variable("UnionValue", 1, data_type=node_id(20_040)),
            value_xml=(
                "<Value><ExtensionObject><TypeId><Identifier>i=20041</Identifier></TypeId>"
                "<Body><ValueUnion><SwitchField>1</SwitchField><Complex/></ValueUnion>"
                "</Body></ExtensionObject></Value>"
            ),
            value_identifiers=(("i=20041", node_id(20_041)),),
        )
        report = validate_model(
            build_model(
                [union, make_data_type("Structure", 22), encoding, opaque, value]
            )
        )
        assert any(
            f.code == "VALUE_UNION_FIELD_INDETERMINATE" for f in report.indeterminate
        )
        assert not any(f.code.startswith("VALUE_") for f in report.errors)

    def test_unsupported_structure_field_is_indeterminate(self) -> None:
        opaque = make_data_type("Opaque", 20_060)
        structure = make_data_type(
            "Holder",
            20_070,
            refs=(
                Reference(
                    target=node_id(22), type_name="HasSubtype", is_forward=False
                ),
                Reference(target=node_id(20_071), type_name="HasEncoding"),
            ),
            definition=Definition(
                kind="Structure",
                name="Holder",
                fields=(StructureField("Odd", node_id(20_060)),),
            ),
        )
        encoding = replace(make_data_type("Holder_DefaultXml", 20_071), is_encoding=True)
        variable = replace(
            make_variable("Held", 1, data_type=node_id(20_070)),
            value_xml=(
                "<Value><ExtensionObject><TypeId><Identifier>i=20071</Identifier></TypeId>"
                "<Body><Holder><Odd/></Holder></Body></ExtensionObject></Value>"
            ),
            value_identifiers=(("i=20071", node_id(20_071)),),
        )
        report = validate_model(
            build_model(
                [structure, make_data_type("Structure", 22), encoding, opaque, variable]
            )
        )
        assert any(
            f.code == "VALUE_STRUCTURE_FIELD_INDETERMINATE"
            for f in report.indeterminate
        )
        assert not any(f.code.startswith("VALUE_") for f in report.errors)

    def test_enumeration_membership_without_values_is_indeterminate(self) -> None:
        # i=29 is the abstract Enumeration supertype: an Enumeration DataType
        # encoded as Int32 whose member values are not loaded cannot be checked
        # for membership — INDETERMINATE instead of a silent pass.
        enumeration = replace(
            make_data_type("Enumeration", 29),
            definition=Definition(
                kind="Enum",
                name="Enumeration",
                enum_values=(EnumValue("A", 0),),
            ),
        )
        variable = replace(
            make_variable("EnumValue", 1, data_type=node_id(29)),
            value_xml='<Value><Int32 xmlns="urn:test">1</Int32></Value>',
        )
        report = validate_model(build_model([enumeration, variable]))
        assert any(
            f.code == "VALUE_ENUMERATION_MEMBERSHIP_INDETERMINATE"
            for f in report.indeterminate
        )
        assert not any(f.code.startswith("VALUE_") for f in report.errors)

    def test_unsupported_value_shapes_are_indeterminate(self) -> None:
        # An opaque (definition-less) DataType has no wire encoding the
        # validator knows: the Value stays unchecked — visibly.
        opaque = make_data_type("Opaque", 20_060)
        variable = replace(
            make_variable("Held", 1, data_type=node_id(20_060)),
            value_xml='<Value><UInt32 xmlns="urn:test">1</UInt32></Value>',
        )
        report = validate_model(build_model([opaque, variable]))
        assert any(
            f.code == "VALUE_CHECK_INDETERMINATE" for f in report.indeterminate
        )
        assert not any(f.code.startswith("VALUE_") for f in report.errors)

        # Structured Values are checked only as scalar or one-dimensional
        # ExtensionObjects; a higher ValueRank is undecidable, not passed.
        structure = make_data_type(
            "Point",
            20_020,
            refs=(
                Reference(
                    target=node_id(22), type_name="HasSubtype", is_forward=False
                ),
                Reference(target=node_id(20_021), type_name="HasEncoding"),
            ),
            definition=Definition(
                kind="Structure",
                name="Point",
                fields=(StructureField("X", node_id(6)),),
            ),
        )
        encoding = replace(make_data_type("Point_DefaultXml", 20_021), is_encoding=True)
        array_variable = replace(
            make_variable("Points", 2, data_type=node_id(20_020), rule=ModellingRule.EXPOSES_ITS_ARRAY),
            value_rank=2,
            value_xml='<Value><UInt32 xmlns="urn:test">1</UInt32></Value>',
        )
        report = validate_model(
            build_model(
                [structure, make_data_type("Structure", 22), encoding, array_variable, make_data_type("Int32", 6)]
            )
        )
        assert any(
            f.code == "VALUE_CHECK_INDETERMINATE" for f in report.indeterminate
        )
        assert not any(f.code.startswith("VALUE_") for f in report.errors)

    def test_value_check_message_names_the_unavailable_cause(self) -> None:
        # The standalone companion-file case: a Value whose declared DataType is
        # not loaded anywhere in the model cannot even have its shape inspected,
        # so the finding must say the DataType is unavailable (and name it)
        # instead of blaming an unsupported structure.  A DataType that is
        # present but definition-less keeps the structured/abstract message.
        variable = replace(
            make_variable("Held", 1, data_type=node_id(20_999)),
            value_xml='<Value><UInt32 xmlns="urn:test">1</UInt32></Value>',
        )
        report = validate_model(build_model([variable]))
        unavailable = [
            f
            for f in report.indeterminate
            if f.code == "VALUE_CHECK_INDETERMINATE"
            and "not available in this model" in f.message
        ]
        assert len(unavailable) == 1
        assert "i=20999" in unavailable[0].message

        opaque = make_data_type("Opaque", 20_060)
        present = replace(
            make_variable("Held", 1, data_type=node_id(20_060)),
            value_xml='<Value><UInt32 xmlns="urn:test">1</UInt32></Value>',
        )
        report = validate_model(build_model([opaque, present]))
        unsupported = [
            f
            for f in report.indeterminate
            if f.code == "VALUE_CHECK_INDETERMINATE"
            and "structured, abstract, or non-scalar" in f.message
        ]
        assert len(unsupported) == 1

    def test_structured_optionset_bit_semantics_is_indeterminate(self) -> None:
        # A structured OptionSet Value is lexically and length-checked, but
        # which declared OptionSet values the bits select is not decoded —
        # the finding says so instead of passing silently.
        structure_base = make_data_type("Structure", 22)
        option_set_base = make_data_type(
            "OptionSet",
            12755,
            refs=ref("HasSubtype", 22),
            definition=Definition(
                kind="Structure",
                name="OptionSet",
                fields=(
                    StructureField("Value", node_id(15)),
                    StructureField("ValidBits", node_id(15)),
                ),
            ),
        )
        option_set = make_data_type(
            "LargeFlags",
            40,
            refs=(
                *ref("HasSubtype", 12755),
                Reference(target=node_id(41), type_name="HasEncoding"),
            ),
            definition=Definition(
                kind="OptionSet",
                name="LargeFlags",
                option_set_values=(OptionSetValue("HighBit", 64),),
            ),
        )
        encoding = replace(
            make_data_type("LargeFlags_DefaultXml", 41),
            role=NodeRole.ENCODING,
            is_encoding=True,
        )
        value = replace(
            make_variable("Flags", 1, data_type=node_id(40)),
            value_xml=(
                "<Value><ExtensionObject><TypeId><Identifier>i=41</Identifier></TypeId>"
                "<Body><LargeFlags><Value>AQ==</Value><ValidBits>/w==</ValidBits>"
                "</LargeFlags></Body></ExtensionObject></Value>"
            ),
            value_identifiers=(("i=41", node_id(41)),),
        )
        report = validate_model(
            build_model(
                [structure_base, option_set_base, option_set, encoding, value, make_data_type("ByteString", 15)]
            )
        )
        assert not any(f.code.startswith("VALUE_") for f in report.errors)
        assert any(
            f.code == "VALUE_OPTIONSET_SEMANTICS_INDETERMINATE"
            for f in report.indeterminate
        )

        # Boundary: without decodable bits there is no skipped semantics to
        # report — the missing-ValidBits length error stands alone.
        no_valid_bits = replace(
            value,
            value_xml=value.value_xml.replace("<ValidBits>/w==</ValidBits>", ""),
        )
        report = validate_model(
            build_model(
                [structure_base, option_set_base, option_set, encoding, no_valid_bits, make_data_type("ByteString", 15)]
            )
        )
        assert any(
            f.code == "VALUE_OPTIONSET_VALIDBITS_LENGTH_MISMATCH" for f in report.errors
        )
        assert not any(
            f.code == "VALUE_OPTIONSET_SEMANTICS_INDETERMINATE"
            for f in report.indeterminate
        )

    def test_custom_argument_datatype_is_indeterminate(self) -> None:
        # An argument whose DataType identifier is not resolved (unloaded
        # value_identifiers) or points at an external namespace stays
        # undecidable instead of passing or erroring as missing.
        value = (
            "<Value><ListOfExtensionObject>"
            "<ExtensionObject><Body><Argument><Name>item</Name>"
            "<DataType><Identifier>i=777</Identifier></DataType></Argument></Body></ExtensionObject>"
            "</ListOfExtensionObject></Value>"
        )
        arguments = replace(
            make_variable("InputArguments", 1, data_type=node_id(296)),
            role=NodeRole.ARGUMENT,
            value_xml=value,
            value_identifiers=(("i=777", node_id(777, "http://example.org/custom/")),),
        )
        report = validate_model(
            build_model([arguments, make_data_type("Argument", 296)]),
            external=frozenset({"http://example.org/custom/"}),
        )
        assert any(
            f.code == "METHOD_ARGUMENT_DATATYPE_INDETERMINATE"
            for f in report.indeterminate
        )
        assert not any(f.code.startswith("METHOD_ARGUMENT") for f in report.errors)

        # The identifier is written but its encoding NodeId never loaded:
        # undecidable, not "missing".
        unresolved = replace(arguments, value_identifiers=())
        report = validate_model(
            build_model([unresolved, make_data_type("Argument", 296)])
        )
        assert any(
            f.code == "METHOD_ARGUMENT_DATATYPE_INDETERMINATE"
            for f in report.indeterminate
        )
        assert not any(f.code.startswith("METHOD_ARGUMENT") for f in report.errors)
