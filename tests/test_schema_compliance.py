"""Schema compliance: exported documents must validate against the official UANodeSet.xsd.

The vendored schema is the OPC Foundation one (MIT), copied into ``tests/data/schema``.
"Spec compliant" is only meaningful if the file an importer checks against accepts our
output, so this test is the contract for the exporter.
"""

from __future__ import annotations

from pathlib import Path

from lxml.etree import XMLSchema
from lxml.etree import parse as xml_parse
from tests.conftest import DATA, Machinery_NS, node_id

from nodeset_linker.exporter.nodeset import (
    INSTANCE_CLASSES,
    PASSTHROUGH_ATTRIBUTES,
    TYPE_CLASSES,
    XML_TAG_FOR_CLASS,
    export,
)
from nodeset_linker.models.node import NODE_CLASS_BY_XML_TAG
from nodeset_linker.models.node_class import NodeClass
from nodeset_linker.repository.model import load_nodesets

FULL = {n.node_id for n in load_nodesets([DATA / "ua_base.xml", DATA / "machinery.xml"]).iter_nodes()}
REDUCED = FULL - {node_id(2500, Machinery_NS)}


def schema(path: Path) -> XMLSchema:
    return XMLSchema(xml_parse(str(path)))


def validate(path: Path, xsd: XMLSchema) -> str | None:
    """Return the validation error text, or ``None`` when the document is valid."""
    document = xml_parse(str(path))
    if xsd.validate(document):
        return None
    return str(xsd.error_log)


def _xsd_node_attributes(schema_root, type_name: str) -> set[str]:  # type: ignore[no-untyped-def]
    namespace = {"xs": "http://www.w3.org/2001/XMLSchema"}
    complex_type = schema_root.find(f"xs:complexType[@name='{type_name}']", namespace)
    assert complex_type is not None, f"XSD type {type_name} is missing"
    attributes = {attribute.get("name") for attribute in complex_type.findall("xs:attribute", namespace)}
    extension = complex_type.find("xs:complexContent/xs:extension", namespace)
    if extension is not None:
        base = extension.get("base")
        if base:
            attributes.update(_xsd_node_attributes(schema_root, base))
        attributes.update(
            attribute.get("name") for attribute in extension.findall("xs:attribute", namespace)
        )
    return {attribute for attribute in attributes if attribute is not None}


def _xsd_node_children(schema_root, type_name: str) -> set[str]:  # type: ignore[no-untyped-def]
    namespace = {"xs": "http://www.w3.org/2001/XMLSchema"}
    complex_type = schema_root.find(f"xs:complexType[@name='{type_name}']", namespace)
    assert complex_type is not None, f"XSD type {type_name} is missing"
    children: set[str] = set()
    sequence = complex_type.find("xs:sequence", namespace)
    if sequence is not None:
        children.update(
            name
            for child in sequence.findall("xs:element", namespace)
            if (name := child.get("name")) is not None
        )
    extension = complex_type.find("xs:complexContent/xs:extension", namespace)
    if extension is not None:
        base = extension.get("base")
        if base:
            children.update(_xsd_node_children(schema_root, base))
        sequence = extension.find("xs:sequence", namespace)
        if sequence is not None:
            children.update(
                name
                for child in sequence.findall("xs:element", namespace)
                if (name := child.get("name")) is not None
            )
    return children


class TestSchemaCompliance:
    def test_runtime_schema_matches_the_test_schema(self, nodeset_schema) -> None:
        runtime_schema = Path(__file__).resolve().parents[1] / "src" / "nodeset_linker" / "data" / "UANodeSet.xsd"
        assert runtime_schema.read_bytes() == nodeset_schema.read_bytes()

    def test_parser_and_exporter_cover_schema_node_classes_and_attributes(
        self, nodeset_schema
    ) -> None:
        namespace = {"xs": "http://www.w3.org/2001/XMLSchema"}
        schema_root = xml_parse(str(nodeset_schema)).getroot()
        choice = schema_root.find(
            "xs:element[@name='UANodeSet']/xs:complexType/xs:sequence/xs:choice", namespace
        )
        assert choice is not None
        schema_tags = {element.get("name") for element in choice.findall("xs:element", namespace)}
        parser_tags = set(NODE_CLASS_BY_XML_TAG) - {"UAInterface"}
        exporter_tags = set(XML_TAG_FOR_CLASS.values())
        assert schema_tags == parser_tags == exporter_tags

        modeled_attributes = {"NodeId", "BrowseName", "SymbolicName"}
        for xml_tag in sorted(schema_tags):
            node_class = NODE_CLASS_BY_XML_TAG[xml_tag]
            supported = set(PASSTHROUGH_ATTRIBUTES[node_class.value]) | modeled_attributes
            if node_class in TYPE_CLASSES:
                supported.add("IsAbstract")
            if node_class in INSTANCE_CLASSES:
                supported.add("ParentNodeId")
            if node_class in {NodeClass.VARIABLE, NodeClass.VARIABLE_TYPE}:
                supported.update({"DataType", "ValueRank", "ArrayDimensions"})
            if node_class is NodeClass.METHOD:
                supported.add("MethodDeclarationId")
            missing = _xsd_node_attributes(schema_root, xml_tag) - supported
            assert not missing, f"{xml_tag} attributes lack parser/exporter representation: {missing}"

    def test_parser_and_exporter_cover_schema_node_children(self, nodeset_schema) -> None:
        namespace = {"xs": "http://www.w3.org/2001/XMLSchema"}
        schema_root = xml_parse(str(nodeset_schema)).getroot()
        choice = schema_root.find(
            "xs:element[@name='UANodeSet']/xs:complexType/xs:sequence/xs:choice", namespace
        )
        assert choice is not None
        tags = {element.get("name") for element in choice.findall("xs:element", namespace)}
        shared = {
            "DisplayName",
            "Description",
            "Category",
            "Documentation",
            "References",
            "RolePermissions",
            "Extensions",
        }
        special = {
            "UAObject": set(),
            "UAVariable": {"Value", "Translation"},
            "UAMethod": {"ArgumentDescription"},
            "UAView": set(),
            "UAObjectType": set(),
            "UAVariableType": {"Value"},
            "UADataType": {"Definition"},
            "UAReferenceType": {"InverseName"},
        }
        for tag in tags:
            assert _xsd_node_children(schema_root, tag) == shared | special[tag]

    def test_full_export_is_schema_valid(self, tmp_path, nodeset_schema) -> None:
        model = load_nodesets([DATA / "ua_base.xml", DATA / "machinery.xml"])
        out = export(model, set(FULL), tmp_path / "full.xml")
        assert validate(out, schema(nodeset_schema)) is None

    def test_reduced_export_is_schema_valid(self, tmp_path, nodeset_schema) -> None:
        model = load_nodesets([DATA / "ua_base.xml", DATA / "machinery.xml"])
        out = export(model, set(REDUCED), tmp_path / "reduced.xml")
        assert validate(out, schema(nodeset_schema)) is None

    def test_source_fixtures_are_schema_valid(self, nodeset_schema) -> None:
        """The fixtures imitate real NodeSet files, so they must pass too."""
        xsd = schema(nodeset_schema)
        assert validate(DATA / "ua_base.xml", xsd) is None
        assert validate(DATA / "machinery.xml", xsd) is None

    def test_legacy_spelling_is_rejected_by_the_schema(self, legacy, nodeset_schema) -> None:
        """The pre-schema spelling is readable but not valid — that is the whole point."""
        assert validate(legacy, schema(nodeset_schema)) is not None

    def test_custom_uri_attributes_are_rejected(self, tmp_path, nodeset_schema) -> None:
        bad = tmp_path / "bad.xml"
        bad.write_text(
            '<UANodeSet xmlns="http://opcfoundation.org/UA/2011/03/UANodeSet.xsd">'
            "<NamespaceUris>"
            '<Uri UriIndex="1" Alias="M">http://example.org/UA/M/</Uri>'
            "</NamespaceUris>"
            '<UADataType NodeId="ns=1;i=1" BrowseName="1:M"/>'
            "</UANodeSet>",
            encoding="utf-8",
        )
        assert validate(bad, schema(nodeset_schema)) is not None

    def test_attribute_form_references_are_rejected(self, tmp_path, nodeset_schema) -> None:
        bad = tmp_path / "bad.xml"
        bad.write_text(
            '<UANodeSet xmlns="http://opcfoundation.org/UA/2011/03/UANodeSet.xsd">'
            '<UAObjectType NodeId="i=1" BrowseName="A">'
            '<References ReferenceType="HasComponent" TargetId="i=2"/></UAObjectType>'
            "</UANodeSet>",
            encoding="utf-8",
        )
        assert validate(bad, schema(nodeset_schema)) is not None

    def test_definition_type_attribute_is_rejected(self, tmp_path, nodeset_schema) -> None:
        bad = tmp_path / "bad.xml"
        bad.write_text(
            '<UANodeSet xmlns="http://opcfoundation.org/UA/2011/03/UANodeSet.xsd">'
            '<UADataType NodeId="i=1" BrowseName="A">'
            '<Definition DefinitionType="Structure"/></UADataType>'
            "</UANodeSet>",
            encoding="utf-8",
        )
        assert validate(bad, schema(nodeset_schema)) is not None
