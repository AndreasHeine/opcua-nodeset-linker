"""Conservative, opt-in instance hierarchy checks."""

from __future__ import annotations

from dataclasses import replace

from click.testing import CliRunner
from tests.conftest import (
    DATA,
    make_method,
    make_object,
    make_object_type,
    make_reference_type,
    node_id,
)

from nodeset_linker.cli.main import main
from nodeset_linker.models.identifiers import ExpandedNodeId, QualifiedName
from nodeset_linker.models.node import Reference, UANode
from nodeset_linker.models.node_class import ModellingRule
from nodeset_linker.parser.nodeset import STANDARD_REFERENCE_TYPE_IDS
from nodeset_linker.repository.model import build_model, load_nodesets
from nodeset_linker.validator.instances import InstanceValidator, validate_instances


def ref(name: str, target: int, forward: bool = True) -> Reference:
    return Reference(
        target=node_id(target), type_name=name,
        reference_type=node_id(STANDARD_REFERENCE_TYPE_IDS[name]), is_forward=forward,
    )


def obj(name: str, number: int, *refs: Reference, rule: ModellingRule = ModellingRule.NO_RULE) -> UANode:
    return replace(make_object(name, number, tuple(refs)), modelling_rule=rule)


def run(nodes: list[UANode], complete: bool = True):
    return validate_instances(build_model(nodes), [node_id(1)], assume_complete=complete)


def codes(report):
    return [f.code for f in report.errors], [f.code for f in report.indeterminate]


def basic(rule: ModellingRule, children: tuple[Reference, ...] = ()) -> list[UANode]:
    return [
        obj("Root", 1, ref("HasTypeDefinition", 2), *children),
        make_object_type("RootType", 2, (ref("HasComponent", 3),)),
        obj("Declaration", 3, ref("HasTypeDefinition", 4), rule=rule),
        make_object_type("ChildType", 4),
    ]


def test_required_missing_is_uncertain_without_complete_snapshot():
    nodes = basic(ModellingRule.MANDATORY)
    assert codes(run(nodes, False))[0] == []
    assert codes(run(nodes, False))[1] == ["INSTANCE_CHECK_INDETERMINATE"]
    assert codes(run(nodes))[0] == ["INSTANCE_REQUIRED_MISSING"]


def test_optional_placeholder_adds_no_constraints_even_with_children():
    nodes = basic(ModellingRule.OPTIONAL_PLACEHOLDER)
    nodes[2] = replace(nodes[2], references=(*nodes[2].references, ref("HasComponent", 5)))
    nodes.append(obj("Nested", 5, ref("HasTypeDefinition", 4), rule=ModellingRule.MANDATORY))
    assert codes(run(nodes)) == ([], [])


def test_mandatory_placeholder_accepts_arbitrary_name_and_many_children():
    nodes = basic(ModellingRule.MANDATORY_PLACEHOLDER, (ref("HasComponent", 6), ref("HasComponent", 7)))
    nodes.extend([obj("One", 6, ref("HasTypeDefinition", 4)), obj("Two", 7, ref("HasTypeDefinition", 4))])
    assert codes(run(nodes)) == ([], [])
    assert codes(run(basic(ModellingRule.MANDATORY_PLACEHOLDER)))[0] == ["INSTANCE_REQUIRED_MISSING"]


def test_mandatory_placeholder_requires_compatible_reference_and_type():
    nodes = basic(ModellingRule.MANDATORY_PLACEHOLDER, (ref("Organizes", 6),))
    nodes.append(obj("Anything", 6, ref("HasTypeDefinition", 4)))
    assert codes(run(nodes))[0] == ["INSTANCE_REQUIRED_MISSING"]
    nodes[0] = obj("Root", 1, ref("HasTypeDefinition", 2), ref("HasComponent", 6))
    nodes[4] = obj("Anything", 6, ref("HasTypeDefinition", 8))
    nodes.append(make_object_type("Other", 8))
    assert codes(run(nodes))[0] == ["INSTANCE_REQUIRED_MISSING"]


def test_placeholder_subtypes_and_inverse_reference():
    nodes = basic(ModellingRule.MANDATORY_PLACEHOLDER)
    nodes.extend([
        obj("Anything", 6, ref("HasTypeDefinition", 8), ref("HasOrderedComponent", 1, False)),
        make_object_type("Derived", 8, (ref("HasSubtype", 4, False),)),
    ])
    assert codes(run(nodes)) == ([], [])


def test_unknown_type_is_not_reported_as_a_violation():
    nodes = basic(ModellingRule.MANDATORY_PLACEHOLDER, (ref("HasComponent", 6),))
    nodes.append(obj("Anything", 6, ref("HasTypeDefinition", 999)))
    assert codes(run(nodes)) == ([], ["INSTANCE_CHECK_INDETERMINATE"])


def test_optional_present_requires_mandatory_nested_child():
    nodes = basic(ModellingRule.OPTIONAL, (ref("HasComponent", 6),))
    nodes[2] = replace(nodes[2], references=(*nodes[2].references, ref("HasComponent", 5)))
    nodes.extend([
        obj("Nested", 5, ref("HasTypeDefinition", 4), rule=ModellingRule.MANDATORY),
        obj("Declaration", 6, ref("HasTypeDefinition", 4)),
    ])
    assert codes(run(nodes))[0] == ["INSTANCE_REQUIRED_MISSING"]
    nodes[0] = obj("Root", 1, ref("HasTypeDefinition", 2))
    assert codes(run(nodes)) == ([], [])


def test_inheritance_override_and_missing_base():
    nodes = basic(ModellingRule.MANDATORY)
    nodes[1] = make_object_type("Derived", 2, (ref("HasSubtype", 10, False),))
    nodes.append(make_object_type("Base", 10, (ref("HasComponent", 3),)))
    assert codes(run(nodes))[0] == ["INSTANCE_REQUIRED_MISSING"]
    nodes.pop()
    assert "INSTANCE_HIERARCHY_INCOMPLETE" in codes(run(nodes))[1]
    assert not run(nodes).errors


def test_unknown_hierarchy_prevents_definite_missing():
    nodes = basic(ModellingRule.MANDATORY)
    nodes[1] = make_object_type("RootType", 2, (ref("HasComponent", 3), ref("HasSubtype", 99, False)))
    errors, warnings = codes(run(nodes))
    assert not errors
    assert "INSTANCE_HIERARCHY_INCOMPLETE" in warnings
    assert "INSTANCE_CHECK_INDETERMINATE" in warnings


def test_reference_subtype_and_forward_base_declaration():
    nodes = basic(ModellingRule.MANDATORY_PLACEHOLDER)
    # HasComponent's base-side subtype declaration is in the model.
    base = make_reference_type("HasComponent", 47, (ref("HasSubtype", 90),))
    custom = make_reference_type("Custom", 90)
    custom_ref = Reference(target=node_id(6), reference_type=node_id(90), type_name="Custom")
    nodes[0] = obj("Root", 1, ref("HasTypeDefinition", 2), custom_ref)
    nodes.extend([base, custom, obj("Different", 6, ref("HasTypeDefinition", 4))])
    assert codes(run(nodes)) == ([], [])


def test_qualified_browse_name_does_not_match_another_namespace():
    nodes = basic(ModellingRule.MANDATORY, (ref("HasComponent", 6),))
    nodes.append(replace(obj("Declaration", 6, ref("HasTypeDefinition", 4)), browse_name=QualifiedName("Declaration", namespace_uri="urn:other")))
    assert codes(run(nodes))[0] == ["INSTANCE_REQUIRED_MISSING"]


def test_optional_child_with_wrong_type_is_not_silently_accepted():
    nodes = basic(ModellingRule.OPTIONAL, (ref("HasComponent", 6),))
    nodes.extend([obj("Declaration", 6, ref("HasTypeDefinition", 8)), make_object_type("Other", 8)])
    assert codes(run(nodes))[0] == ["INSTANCE_CHILD_INCOMPATIBLE"]
    assert codes(run(nodes, False))[1] == ["INSTANCE_CHECK_INDETERMINATE"]


def test_multiple_required_references_must_reach_same_child():
    nodes = basic(ModellingRule.MANDATORY, (ref("HasComponent", 6), ref("Organizes", 7)))
    nodes[1] = replace(nodes[1], references=(*nodes[1].references, ref("Organizes", 3)))
    nodes.extend([obj("Declaration", 6, ref("HasTypeDefinition", 4)), obj("Declaration", 7, ref("HasTypeDefinition", 4))])
    assert codes(run(nodes))[0] == ["INSTANCE_CHILD_INCOMPATIBLE"]
    nodes[0] = obj("Root", 1, ref("HasTypeDefinition", 2), ref("HasComponent", 6), ref("Organizes", 6))
    assert codes(run(nodes)) == ([], [])


def test_additional_nonhierarchical_reference_must_reach_same_child():
    nodes = basic(ModellingRule.MANDATORY, (ref("HasComponent", 6),))
    extra = Reference(target=node_id(3), reference_type=node_id(90), type_name="Extra")
    nodes[1] = replace(nodes[1], references=(*nodes[1].references, extra))
    nodes.extend([
        obj("Declaration", 6, ref("HasTypeDefinition", 4)),
        make_reference_type("Extra", 90, (ref("HasSubtype", 32, False),)),
    ])
    assert codes(run(nodes))[0] == ["INSTANCE_CHILD_INCOMPATIBLE"]
    nodes[0] = replace(nodes[0], references=(*nodes[0].references, replace(extra, target=node_id(6))))
    assert codes(run(nodes)) == ([], [])


def test_method_placeholder_uses_name_and_does_not_check_arguments():
    nodes = basic(ModellingRule.MANDATORY_PLACEHOLDER, (ref("HasComponent", 6),))
    nodes[2] = replace(make_method("Calibrate", 3), modelling_rule=ModellingRule.MANDATORY_PLACEHOLDER)
    nodes.append(make_method("Calibrate", 6))
    assert codes(run(nodes)) == ([], [])
    nodes[4] = make_method("Different", 6)
    assert codes(run(nodes))[0] == ["INSTANCE_REQUIRED_MISSING"]
    nodes[2] = replace(nodes[2], modelling_rule=ModellingRule.OPTIONAL_PLACEHOLDER)
    assert codes(run(nodes)) == ([], [])
    nodes[2] = replace(nodes[2], modelling_rule=ModellingRule.OPTIONAL)
    nodes[4] = make_method("Calibrate", 6)
    assert codes(run(nodes))[1] == ["INSTANCE_METHOD_ARGUMENTS_UNCHECKED"]


def test_unsupported_rule_and_recursive_hierarchy_are_indeterminate():
    nodes = basic(ModellingRule.MANDATORY)
    nodes[2] = obj("Declaration", 3, ref("HasModellingRule", 555))
    assert codes(run(nodes))[1] == ["INSTANCE_HIERARCHY_INCOMPLETE"]
    nodes[2] = obj("Declaration", 3, ref("HasComponent", 3), rule=ModellingRule.MANDATORY)
    errors, warnings = codes(run(nodes))
    assert not errors
    assert "INSTANCE_HIERARCHY_INCOMPLETE" in warnings
    assert "INSTANCE_CHECK_INDETERMINATE" in warnings


def test_type_hierarchy_cycle_and_invalid_type_are_indeterminate():
    nodes = basic(ModellingRule.MANDATORY)
    nodes[1] = make_object_type("RootType", 2, (ref("HasComponent", 3), ref("HasSubtype", 2, False)))
    assert "INSTANCE_HIERARCHY_INCOMPLETE" in codes(run(nodes))[1]
    nodes[1] = make_object("NotAType", 2)
    assert codes(run(nodes))[1] == ["INSTANCE_HIERARCHY_INCOMPLETE"]


def test_traversal_limit_is_reported_as_indeterminate(monkeypatch):
    monkeypatch.setattr("nodeset_linker.validator.instances._MAX_DECLARATION_PATHS", 1)
    nodes = basic(ModellingRule.MANDATORY)
    nodes[2] = replace(nodes[2], references=(*nodes[2].references, ref("HasComponent", 5)))
    nodes.append(obj("Nested", 5, ref("HasTypeDefinition", 4), rule=ModellingRule.MANDATORY))
    errors, warnings = codes(run(nodes))
    assert not errors
    assert "INSTANCE_HIERARCHY_INCOMPLETE" in warnings
    assert "INSTANCE_CHECK_INDETERMINATE" in warnings


def test_validator_can_be_reused_without_accumulating_findings():
    validator = InstanceValidator(build_model(basic(ModellingRule.MANDATORY)), assume_complete=True)
    first = validator.validate([node_id(1)])
    second = validator.validate([node_id(1)])
    assert codes(first) == codes(second) == (["INSTANCE_REQUIRED_MISSING"], [])
    assert not first.ok and first.complete


def test_declaration_use_tightens_child_modelling_rules():
    # Root is used as an InstanceDeclaration: a TypeDefinitionNode references it
    # hierarchically, so §6.4.4.3 Case 2 governs its children's ModellingRules.
    nodes = [
        obj("Root", 1, ref("HasTypeDefinition", 2), ref("HasComponent", 5)),
        make_object_type("RootType", 2, (ref("HasComponent", 3),)),
        obj("Declaration", 3, ref("HasTypeDefinition", 4), rule=ModellingRule.MANDATORY),
        make_object_type("ChildType", 4),
        obj("Declaration", 5, ref("HasTypeDefinition", 4), rule=ModellingRule.OPTIONAL),
        make_object_type("OwnerType", 6, (ref("HasComponent", 1),)),
    ]
    # OPTIONAL loosens MANDATORY; Table 21 tightens only.
    assert codes(run(nodes)) == (["INSTANCE_MODELLING_RULE_VIOLATION"], [])
    # Without a complete snapshot the violation is not definite.
    assert codes(run(nodes, False)) == ([], ["INSTANCE_CHECK_INDETERMINATE"])


def test_declaration_use_allows_table_21_tightening():
    nodes = [
        obj("Root", 1, ref("HasTypeDefinition", 2), ref("HasComponent", 5)),
        make_object_type("RootType", 2, (ref("HasComponent", 3),)),
        obj("Declaration", 3, ref("HasTypeDefinition", 4), rule=ModellingRule.OPTIONAL),
        make_object_type("ChildType", 4),
        obj("Declaration", 5, ref("HasTypeDefinition", 4), rule=ModellingRule.MANDATORY),
        make_object_type("OwnerType", 6, (ref("HasComponent", 1),)),
    ]
    # OPTIONAL may tighten to MANDATORY, so nothing is reported.
    assert codes(run(nodes)) == ([], [])


def test_declaration_use_tolerates_dropped_rule():
    # §6.4.4.3 Case 2 says declaration children "maintain" their rule, but the pinned
    # official corpus drops rules on leaf declaration children (e.g. the
    # TrueState/FalseState children of EnabledState under ConditionType), Case 1
    # allows absent rules and a leaf's rule is inert. Dropping stays a documented
    # scoping limit, not a violation.
    nodes = [
        obj("Root", 1, ref("HasTypeDefinition", 2), ref("HasComponent", 5)),
        make_object_type("RootType", 2, (ref("HasComponent", 3),)),
        obj("Declaration", 3, ref("HasTypeDefinition", 4), rule=ModellingRule.OPTIONAL),
        make_object_type("ChildType", 4),
        obj("Declaration", 5, ref("HasTypeDefinition", 4)),
        make_object_type("OwnerType", 6, (ref("HasComponent", 1),)),
    ]
    assert codes(run(nodes)) == ([], [])


def test_plain_instance_may_change_modelling_rules():
    # Root is only referenced from another instance: Case 1 applies, so any rule —
    # even one contradicting Table 21 — or none at all is allowed.
    nodes = [
        obj("Root", 1, ref("HasTypeDefinition", 2), ref("HasComponent", 5)),
        make_object_type("RootType", 2, (ref("HasComponent", 3),)),
        obj("Declaration", 3, ref("HasTypeDefinition", 4), rule=ModellingRule.MANDATORY),
        make_object_type("ChildType", 4),
        obj("Declaration", 5, ref("HasTypeDefinition", 4), rule=ModellingRule.OPTIONAL),
        obj("Sibling", 7, ref("HasComponent", 1)),
    ]
    assert codes(run(nodes)) == ([], [])


def test_declaration_use_checks_children_indirectly_too():
    # Case 2 covers instances referenced directly *or indirectly* from the root.
    nodes = [
        obj("Root", 1, ref("HasTypeDefinition", 2), ref("HasComponent", 5)),
        make_object_type("RootType", 2, (ref("HasComponent", 3),)),
        obj("Declaration", 3, ref("HasTypeDefinition", 4), ref("HasComponent", 9),
            rule=ModellingRule.OPTIONAL),
        make_object_type("ChildType", 4),
        obj("Declaration", 5, ref("HasTypeDefinition", 4), ref("HasComponent", 8),
            rule=ModellingRule.OPTIONAL),
        make_object_type("GrandType", 7),
        obj("GrandChild", 8, ref("HasTypeDefinition", 7), rule=ModellingRule.OPTIONAL),
        obj("GrandChild", 9, ref("HasTypeDefinition", 7), rule=ModellingRule.MANDATORY),
        make_object_type("OwnerType", 6, (ref("HasComponent", 1),)),
    ]
    # OPTIONAL under MANDATORY two levels down is still a Case-2 violation.
    assert codes(run(nodes)) == (["INSTANCE_MODELLING_RULE_VIOLATION"], [])


def test_declaration_use_unknown_trigger_is_indeterminate():
    nodes = [
        obj("Root", 1, ref("HasTypeDefinition", 2), ref("HasComponent", 5)),
        make_object_type("RootType", 2, (ref("HasComponent", 3),)),
        obj("Declaration", 3, ref("HasTypeDefinition", 4), rule=ModellingRule.OPTIONAL),
        make_object_type("ChildType", 4),
        obj("Declaration", 5, ref("HasTypeDefinition", 4)),
    ]
    # A backwards reference says an unloaded node uses Root as a declaration...
    dangling = Reference(target=node_id(7), reference_type=node_id(47),
                         type_name="HasComponent", is_forward=False)
    nodes[0] = obj("Root", 1, ref("HasTypeDefinition", 2), ref("HasComponent", 5), dangling)
    # ...and a type node uses it over a reference type that cannot be resolved.
    unknown_ref = Reference(target=node_id(1), reference_type=node_id(999), type_name="UnknownRef")
    nodes.append(make_object_type("Owner", 6, (unknown_ref,)))
    errors, warnings = codes(run(nodes))
    assert errors == []
    assert warnings == ["INSTANCE_DECLARATION_USE_UNKNOWN"]


def test_declaration_use_uncovered_rules_are_indeterminate():
    owner = make_object_type("OwnerType", 6, (ref("HasComponent", 1),))
    # An actual rule outside Table 21 keeps the retention question open...
    nodes = [
        obj("Root", 1, ref("HasTypeDefinition", 2), ref("HasComponent", 5)),
        make_object_type("RootType", 2, (ref("HasComponent", 3),)),
        obj("Declaration", 3, ref("HasTypeDefinition", 4), rule=ModellingRule.MANDATORY),
        make_object_type("ChildType", 4),
        obj("Declaration", 5, ref("HasTypeDefinition", 4), rule=ModellingRule.EXPOSES_ITS_ARRAY),
        owner,
    ]
    assert codes(run(nodes)) == ([], ["INSTANCE_MODELLING_RULE_INDETERMINATE"])
    # ...as does a declared rule outside Table 21.
    nodes[2] = obj("Declaration", 3, ref("HasTypeDefinition", 4),
                   rule=ModellingRule.EXPOSES_ITS_ARRAY)
    assert codes(run(nodes)) == ([], ["INSTANCE_MODELLING_RULE_INDETERMINATE"])


def test_declaration_use_vendor_rule_child_is_indeterminate():
    # §6.4.4.1 permits vendor-defined ModellingRules.  The parser keeps such a rule as a
    # HasModellingRule reference edge (the standard rules become node attributes), so a
    # Case-2 child carrying one has rule evidence Table 21 cannot judge: it stays
    # indeterminate instead of passing like a genuinely absent rule.
    nodes = [
        obj("Root", 1, ref("HasTypeDefinition", 2), ref("HasComponent", 5)),
        make_object_type("RootType", 2, (ref("HasComponent", 3),)),
        obj("Declaration", 3, ref("HasTypeDefinition", 4), rule=ModellingRule.MANDATORY),
        make_object_type("ChildType", 4),
        obj("Declaration", 5, ref("HasTypeDefinition", 4), ref("HasModellingRule", 555)),
        make_object_type("OwnerType", 6, (ref("HasComponent", 1),)),
    ]
    assert codes(run(nodes, False)) == ([], ["INSTANCE_MODELLING_RULE_INDETERMINATE"])
    # Even a complete snapshot cannot decide a vendor rule against Table 21.
    assert codes(run(nodes)) == ([], ["INSTANCE_MODELLING_RULE_INDETERMINATE"])


def test_plain_instance_may_carry_vendor_rules():
    # Case 1 allows any rule — including a vendor-defined one — so the retention check
    # does not run and the vendor edge is not flagged.
    nodes = [
        obj("Root", 1, ref("HasTypeDefinition", 2), ref("HasComponent", 5)),
        make_object_type("RootType", 2, (ref("HasComponent", 3),)),
        obj("Declaration", 3, ref("HasTypeDefinition", 4), rule=ModellingRule.MANDATORY),
        make_object_type("ChildType", 4),
        obj("Declaration", 5, ref("HasTypeDefinition", 4), ref("HasModellingRule", 555)),
        obj("Sibling", 7, ref("HasComponent", 1)),
    ]
    assert codes(run(nodes)) == ([], [])


def _showcase_id(number):
    return ExpandedNodeId.parse(f"nsu=http://umati.org/UA/ShowCaseMachineTool/;i={number}")


def _machine_tool_id(number):
    return ExpandedNodeId.parse(f"nsu=http://opcfoundation.org/UA/MachineTool/;i={number}")


def test_showcase_tools_optional_placeholder_and_nested_instances():
    model = load_nodesets([DATA / "showcase_placeholder.xml"])
    tools = _showcase_id(5014)
    assert model.get(_machine_tool_id(98)).modelling_rule is ModellingRule.OPTIONAL_PLACEHOLDER
    direct = validate_instances(model, [tools], assume_complete=True)
    assert direct.instances_checked == 1
    assert codes(direct) == ([], [])
    root = _showcase_id(5003)
    root_only = validate_instances(model, [root], assume_complete=True)
    nested = validate_instances(model, [root], assume_complete=True, include_nested=True)
    assert root_only.instances_checked == 1
    assert nested.instances_checked == 4
    assert codes(nested) == ([], [])
    # Optional placeholders allow zero children, even in a complete snapshot.
    node = model.nodes[tools]
    model.nodes[tools] = node.with_references(tuple(r for r in node.references if r.target != _showcase_id(5017)))
    empty = validate_instances(model, [root], assume_complete=True, include_nested=True)
    assert empty.instances_checked == 3
    assert codes(empty) == ([], [])


def test_nested_type_is_checked_independently_of_enclosing_declarations():
    model = load_nodesets([DATA / "showcase_placeholder.xml"])
    tools = _showcase_id(5014)
    node = model.nodes[tools]
    model.nodes[tools] = node.with_references(tuple(r for r in node.references if r.target != _showcase_id(5017)))
    placeholder = _machine_tool_id(98)
    model.nodes[placeholder] = replace(model.nodes[placeholder], modelling_rule=ModellingRule.MANDATORY_PLACEHOLDER)
    assert codes(validate_instances(model, [_showcase_id(5003)], assume_complete=True)) == ([], [])
    nested = validate_instances(model, [_showcase_id(5003)], assume_complete=True, include_nested=True)
    assert [(item.code, item.instance) for item in nested.errors] == [("INSTANCE_REQUIRED_MISSING", tools)]


def test_placeholder_child_is_checked_against_its_own_type():
    model = load_nodesets([DATA / "showcase_placeholder.xml"])
    tool_type, declaration = _machine_tool_id(50), _machine_tool_id(600)
    node = model.nodes[tool_type]
    model.nodes[tool_type] = replace(node, references=(*node.references, Reference(
        target=declaration, reference_type=node_id(47), type_name="HasComponent"
    )))
    model.nodes[declaration] = replace(
        obj("RequiredByToolType", 600, rule=ModellingRule.MANDATORY),
        node_id=declaration,
        references=(Reference(target=_machine_tool_id(49), reference_type=node_id(40),
                              type_name="HasTypeDefinition"),),
    )
    report = validate_instances(model, [_showcase_id(5003)], assume_complete=True, include_nested=True)
    assert [(item.code, item.instance) for item in report.errors] == [
        ("INSTANCE_REQUIRED_MISSING", _showcase_id(5017))
    ]


def test_nested_cycles_and_shared_instances_are_checked_once():
    model = load_nodesets([DATA / "showcase_placeholder.xml"])
    tool = _showcase_id(5017)
    model.nodes[tool] = replace(model.nodes[tool], references=(*model.nodes[tool].references, Reference(
        target=_showcase_id(5003), reference_type=node_id(47), type_name="HasComponent"
    )))
    report = validate_instances(model, [_showcase_id(5003), tool], include_nested=True)
    assert report.instances_checked == 4
    assert codes(report) == ([], [])


def test_nested_ambiguous_declarations_are_not_treated_as_instances():
    model = load_nodesets([DATA / "showcase_placeholder.xml"])
    tool = _showcase_id(5017)
    model.nodes[tool] = replace(model.nodes[tool], modelling_rule=ModellingRule.OPTIONAL)
    report = validate_instances(model, [_showcase_id(5003)], include_nested=True)
    assert report.instances_checked == 3
    assert "INSTANCE_NESTED_DECLARATION_AMBIGUOUS" in codes(report)[1]
    explicit = validate_instances(model, [_showcase_id(5003), tool], include_nested=True)
    assert explicit.instances_checked == 4
    assert codes(explicit) == ([], [])


def test_nested_traversal_reports_unknown_and_unresolved_references():
    model = load_nodesets([DATA / "showcase_placeholder.xml"])
    root = _showcase_id(5003)
    child = _showcase_id(5017)
    missing = _showcase_id(9999)
    extra = (
        Reference(target=child, reference_type=node_id(999), type_name="UnknownCustom"),
        Reference(target=missing, reference_type=node_id(47), type_name="HasComponent"),
    )
    model.nodes[root] = replace(model.nodes[root], references=(*model.nodes[root].references, *extra))
    report = validate_instances(model, [root], include_nested=True)
    warnings = codes(report)[1]
    assert "INSTANCE_NESTED_REFERENCE_UNKNOWN" in warnings
    assert "INSTANCE_NESTED_TARGET_UNRESOLVED" in warnings
    # The same child is still reached by its known hierarchical path.
    assert report.instances_checked == 4


def test_nested_traversal_limit_is_indeterminate(monkeypatch):
    monkeypatch.setattr("nodeset_linker.validator.instances._MAX_NESTED_INSTANCES", 1)
    model = load_nodesets([DATA / "showcase_placeholder.xml"])
    report = validate_instances(model, [_showcase_id(5003)], include_nested=True)
    assert report.instances_checked == 1
    assert "INSTANCE_NESTED_LIMIT" in codes(report)[1]


def test_cli_nested_instance_option():
    args = ["validate", str(DATA / "showcase_placeholder.xml"), "--instance-conformance",
            "--instance", _showcase_id(5003).as_xml(), "--include-nested-instances"]
    result = CliRunner().invoke(main, args)
    assert result.exit_code == 0, result.output
    assert "instances: 4" in result.output
    assert "INSTANCE_HIERARCHY_INCOMPLETE" not in result.output
    invalid = CliRunner().invoke(main, ["validate", str(DATA / "showcase_placeholder.xml"), "--include-nested-instances"])
    assert invalid.exit_code == 2


def test_cli_instance_context_and_completeness(tmp_path):
    instance = tmp_path / "instance.xml"
    types = tmp_path / "types.xml"
    instance.write_text('''<UANodeSet xmlns="http://opcfoundation.org/UA/2011/03/UANodeSet.xsd">
      <UAObject NodeId="i=1000" BrowseName="Root"><References>
        <Reference ReferenceType="i=40">i=1001</Reference>
      </References></UAObject></UANodeSet>''', encoding="utf-8")
    types.write_text('''<UANodeSet xmlns="http://opcfoundation.org/UA/2011/03/UANodeSet.xsd">
      <UAObjectType NodeId="i=58" BrowseName="BaseObjectType" />
      <UAObjectType NodeId="i=1001" BrowseName="RootType"><References>
        <Reference ReferenceType="i=45" IsForward="false">i=58</Reference>
        <Reference ReferenceType="i=47">i=1002</Reference>
      </References></UAObjectType>
      <UAObject NodeId="i=1002" BrowseName="Child"><References>
        <Reference ReferenceType="i=37">i=78</Reference>
        <Reference ReferenceType="i=40">i=1003</Reference>
      </References></UAObject>
      <UAObjectType NodeId="i=1003" BrowseName="ChildType"><References>
        <Reference ReferenceType="i=45" IsForward="false">i=58</Reference>
      </References></UAObjectType>
      </UANodeSet>''', encoding="utf-8")
    args = ["validate", str(instance), "--instance-conformance", "--instance", "i=1000", "--context", str(types)]
    partial = CliRunner().invoke(main, args)
    assert partial.exit_code == 0, partial.output
    assert "INSTANCE_CHECK_INDETERMINATE" in partial.output
    assert "PASSED WITH WARNINGS" in partial.output
    gate = CliRunner().invoke(main, [*args, "--fail-on-indeterminate"])
    assert gate.exit_code == 1
    complete = CliRunner().invoke(main, [*args, "--assume-complete"])
    assert complete.exit_code == 1
    assert "INSTANCE_REQUIRED_MISSING" in complete.output


def test_cli_requires_explicit_instance():
    result = CliRunner().invoke(main, ["validate", str(DATA / "ua_base.xml"), "--instance-conformance"])
    assert result.exit_code == 2
    assert "requires at least one --instance" in result.output


def test_cli_reports_missing_instance_and_invalid_identifiers():
    args = ["validate", str(DATA / "ua_base.xml"), "--instance-conformance", "--instance"]
    result = CliRunner().invoke(main, [*args, "i=999999"])
    assert result.exit_code == 1
    assert "INSTANCE_ROOT_INVALID" in result.output
    invalid = CliRunner().invoke(main, [*args, "ns=2;i=1"])
    assert invalid.exit_code == 2
