"""Standard and legacy modelling rule IDs, including companion namespace collisions."""

from __future__ import annotations

import pytest
from tests.conftest import DATA

from nodeset_linker.exporter.nodeset import export
from nodeset_linker.models.identifiers import ExpandedNodeId
from nodeset_linker.models.node_class import ModellingRule
from nodeset_linker.repository.model import load_nodesets


@pytest.mark.parametrize(
    ("number", "expected"),
    [("11508", ModellingRule.OPTIONAL_PLACEHOLDER),
     ("11510", ModellingRule.MANDATORY_PLACEHOLDER),
     ("463", ModellingRule.OPTIONAL_PLACEHOLDER),
     ("462", ModellingRule.MANDATORY_PLACEHOLDER)],
)
def test_parse_standard_and_legacy_placeholder_ids(tmp_path, number, expected):
    path = tmp_path / "input.xml"
    path.write_text(f'''<UANodeSet xmlns="http://opcfoundation.org/UA/2011/03/UANodeSet.xsd">
      <UAObjectType NodeId="i=58" BrowseName="BaseObjectType" />
      <UAObject NodeId="i=1000" BrowseName="Test"><References>
            <Reference ReferenceType="i=40">i=58</Reference>
            <Reference ReferenceType="i=37">i={number}</Reference>
      </References></UAObject></UANodeSet>''', encoding="utf-8")
    model = load_nodesets([path])
    assert model.get(ExpandedNodeId.parse("i=1000")).modelling_rule is expected
    out = export(model, set(model.nodes), tmp_path / "out.xml")
    text = out.read_text(encoding="utf-8")
    standard = "11508" if expected is ModellingRule.OPTIONAL_PLACEHOLDER else "11510"
    assert f">i={standard}</Reference>" in text
    assert load_nodesets([out]).get(ExpandedNodeId.parse("i=1000")).modelling_rule is expected


def test_exposes_its_array_modelling_rule_round_trips(tmp_path):
    path = tmp_path / "input.xml"
    path.write_text('''<UANodeSet xmlns="http://opcfoundation.org/UA/2011/03/UANodeSet.xsd">
      <UAObjectType NodeId="i=58" BrowseName="BaseObjectType" />
      <UAObject NodeId="i=1000" BrowseName="Test"><References>
            <Reference ReferenceType="i=40">i=58</Reference>
            <Reference ReferenceType="i=37">i=83</Reference>
      </References></UAObject></UANodeSet>''', encoding="utf-8")
    node_id = ExpandedNodeId.parse("i=1000")
    model = load_nodesets([path])
    assert model.get(node_id).modelling_rule is ModellingRule.EXPOSES_ITS_ARRAY
    output = export(model, set(model.nodes), tmp_path / "out.xml")
    assert ">i=83</Reference>" in output.read_text(encoding="utf-8")
    assert load_nodesets([output]).get(node_id).modelling_rule is ModellingRule.EXPOSES_ITS_ARRAY


@pytest.mark.parametrize("target", ["ns=1;i=11508", "ns=1;i=463", "s=11508", "ns=1;i=78"])
def test_vendor_or_string_rule_target_is_not_a_standard_rule(tmp_path, target):
    path = tmp_path / "input.xml"
    path.write_text(f'''<UANodeSet xmlns="http://opcfoundation.org/UA/2011/03/UANodeSet.xsd">
      <NamespaceUris><Uri>urn:vendor</Uri></NamespaceUris>
      <UAObject NodeId="i=1000" BrowseName="Test"><References>
        <Reference ReferenceType="i=37">{target}</Reference>
      </References></UAObject></UANodeSet>''', encoding="utf-8")
    node = load_nodesets([path]).get(ExpandedNodeId.parse("i=1000"))
    assert node.modelling_rule is ModellingRule.NO_RULE
    assert len(node.references) == 1


@pytest.mark.parametrize("target,expected", [
    ("i=11508", ModellingRule.OPTIONAL_PLACEHOLDER),
    ("i=11510", ModellingRule.MANDATORY_PLACEHOLDER),
    ("ns=1;i=11508", ModellingRule.NO_RULE),
    ("s=11508", ModellingRule.NO_RULE),
])
def test_legacy_modelling_rule_attribute_is_namespace_aware(tmp_path, target, expected):
    path = tmp_path / "input.xml"
    path.write_text(f'''<UANodeSet xmlns="http://opcfoundation.org/UA/2011/03/UANodeSet.xsd">
      <NamespaceUris><Uri>urn:vendor</Uri></NamespaceUris>
      <UAObject NodeId="i=1000" BrowseName="Test"><ModellingRule Id="{target}" /></UAObject>
      </UANodeSet>''', encoding="utf-8")
    node = load_nodesets([path]).get(ExpandedNodeId.parse("i=1000"))
    assert node.modelling_rule is expected


def test_vendor_reference_type_with_standard_numeric_id_is_not_has_modelling_rule(tmp_path):
    path = tmp_path / "input.xml"
    path.write_text('''<UANodeSet xmlns="http://opcfoundation.org/UA/2011/03/UANodeSet.xsd">
      <NamespaceUris><Uri>urn:vendor</Uri></NamespaceUris>
      <UAObject NodeId="i=1000" BrowseName="Test"><References>
        <Reference ReferenceType="ns=1;i=37">i=11508</Reference>
      </References></UAObject></UANodeSet>''', encoding="utf-8")
    node = load_nodesets([path]).get(ExpandedNodeId.parse("i=1000"))
    assert node.modelling_rule is ModellingRule.NO_RULE
    assert len(node.references) == 1


def test_showcase_tool_placeholder_is_parsed_and_round_trips(tmp_path):
    model = load_nodesets([DATA / "showcase_placeholder.xml"])
    placeholder = ExpandedNodeId.parse("nsu=http://opcfoundation.org/UA/MachineTool/;i=98")
    assert model.get(placeholder).modelling_rule is ModellingRule.OPTIONAL_PLACEHOLDER
    out = export(model, set(model.nodes), tmp_path / "showcase.xml")
    assert ">i=11508</Reference>" in out.read_text(encoding="utf-8")
    reloaded = load_nodesets([out])
    assert reloaded.get(placeholder).modelling_rule is ModellingRule.OPTIONAL_PLACEHOLDER
