"""Export tests: the reduced NodeSet is schema-valid, self-contained and deterministic."""

from __future__ import annotations

import pytest
from lxml.etree import parse as xml_parse
from tests.conftest import DATA, UA_NS, Machinery_NS, node_id

from nodeset_linker.exporter.nodeset import (
    NODESET_XML_NAMESPACE,
    NamespaceIndexAssigner,
    NodeSetExporter,
    export,
    export_closure,
)
from nodeset_linker.models.identifiers import ExpandedNodeId, NodeId, QualifiedName
from nodeset_linker.models.namespace import Namespace
from nodeset_linker.models.namespace_metadata import TYPES_XML_NAMESPACE
from nodeset_linker.models.node import (
    Definition,
    LocalizedText,
    OptionSetValue,
    Reference,
    StructureField,
    UADataType,
    UANode,
    UAObject,
    UAReferenceType,
    UnionAlternative,
)
from nodeset_linker.models.node_class import NodeClass, NodeRole
from nodeset_linker.repository.model import build_model, load_nodesets
from nodeset_linker.utils.errors import ExportError

FULL = {n.node_id for n in load_nodesets([DATA / "ua_base.xml", DATA / "machinery.xml"]).iter_nodes()}
# Dropping one machinery node reduces the namespace while its metadata object survives.
REDUCED = FULL - {node_id(2500, Machinery_NS)}


def root_of(path) -> object:  # type: ignore[no-untyped-def]
    return xml_parse(str(path)).getroot()


def node_ids(path) -> list[str]:  # type: ignore[no-untyped-def]
    root = root_of(path)
    return [element.get("NodeId") for element in root if element.tag.endswith("UAObject") or element.tag.endswith("UAVariable")]


def subset_value(path, node_id: str = "ns=1;i=15005") -> str | None:  # type: ignore[no-untyped-def]
    """The ``IsNamespaceSubset`` value of one namespace metadata property."""
    root = root_of(path)
    for element in root:
        if (
            not element.tag.endswith("UAVariable")
            or element.get("BrowseName") != "IsNamespaceSubset"
            or element.get("NodeId") != node_id
        ):
            continue
        for child in element:
            if child.tag.endswith("Value"):
                for inner in child:
                    if inner.tag == f"{{{TYPES_XML_NAMESPACE}}}Boolean":
                        return (inner.text or "").strip()
    return None


class TestExport:
    def test_export_writes_schema_namespaced_document(self, tmp_path) -> None:
        model = load_nodesets([DATA / "ua_base.xml", DATA / "machinery.xml"])
        keep = {
            n.node_id
            for n in model.iter_nodes()
            if n.browse_name.name in {"UnrelatedMachineType", "BaseMachineType", "BaseObjectType"}
        }
        # This low-level serialization test chooses only a few type nodes, so it is
        # intentionally not a semantically complete ModelTable export.
        out = export(model, keep, tmp_path / "reduced.xml", validate=False)
        root = root_of(out)
        assert root.tag == f"{{{NODESET_XML_NAMESPACE}}}UANodeSet"
        names = {el.get("BrowseName") for el in root if el.tag.startswith(f"{{{NODESET_XML_NAMESPACE}}}UA")}
        assert {"BaseObjectType", "BaseMachineType", "UnrelatedMachineType"} <= names
        # Only namespace 0 is used, so no Uri table is written.
        assert root.find(f"{{{NODESET_XML_NAMESPACE}}}NamespaceUris") is None

    def test_merged_export_preserves_root_level_extensions(self, tmp_path) -> None:
        source = tmp_path / "source.xml"
        source.write_text(
            '<UANodeSet xmlns="http://opcfoundation.org/UA/2011/03/UANodeSet.xsd">'
            '<Extensions><Extension><VendorInfo xmlns="urn:vendor">keep me</VendorInfo>'
            '</Extension></Extensions><UAObject NodeId="i=1" BrowseName="Node"/>'
            '</UANodeSet>',
            encoding="utf-8",
        )
        model = load_nodesets([source])

        output = export(
            model,
            set(model.nodes),
            tmp_path / "merged.xml",
            validate=False,
            mark_namespace_subsets=False,
        )

        root = root_of(output)
        extensions = root.find(f"{{{NODESET_XML_NAMESPACE}}}Extensions")
        assert extensions is not None
        assert len(extensions) == 1
        assert "keep me" in output.read_text(encoding="utf-8")

    def test_method_argument_descriptions_round_trip(self, tmp_path) -> None:
        source = tmp_path / "method.xml"
        source.write_text(
            '<UANodeSet xmlns="http://opcfoundation.org/UA/2011/03/UANodeSet.xsd">'
            '<UAMethod NodeId="i=1" BrowseName="Read"><ArgumentDescription>'
            '<Name>Input</Name><Description Locale="en">Request identifier</Description>'
            '</ArgumentDescription></UAMethod></UANodeSet>',
            encoding="utf-8",
        )
        model = load_nodesets([source])

        output = export(
            model,
            set(model.nodes),
            tmp_path / "method-output.xml",
            validate=False,
            mark_namespace_subsets=False,
        )

        method = next(element for element in root_of(output) if element.tag.endswith("UAMethod"))
        argument = next(
            element for element in method if element.tag.endswith("ArgumentDescription")
        )
        assert next(child for child in argument if child.tag.endswith("Name")).text == "Input"
        description = next(child for child in argument if child.tag.endswith("Description"))
        assert description.text == "Request identifier"
        assert description.get("Locale") == "en"

    def test_node_and_model_role_permissions_survive_namespace_reindexing(self, tmp_path) -> None:
        source = tmp_path / "role-permissions.xml"
        source.write_text(
            '<UANodeSet xmlns="http://opcfoundation.org/UA/2011/03/UANodeSet.xsd">'
            '<NamespaceUris><Uri>http://vendor.example/model</Uri><Uri>urn:filler</Uri></NamespaceUris>'
            '<Models><Model ModelUri="http://vendor.example/model" AccessRestrictions="4">'
            '<RolePermissions><RolePermission Permissions="1">ns=1;i=2</RolePermission>'
            '</RolePermissions></Model></Models>'
            '<UAObject NodeId="ns=1;i=1" BrowseName="1:Role"><DisplayName>Role</DisplayName>'
            '</UAObject><UAObject NodeId="ns=1;i=2" BrowseName="1:ModelRole">'
            '<DisplayName>ModelRole</DisplayName></UAObject>'
            '<UAObject NodeId="ns=1;i=3" BrowseName="1:Node"><RolePermissions>'
            '<RolePermission Permissions="2">ns=1;i=1</RolePermission>'
            '</RolePermissions></UAObject></UANodeSet>',
            encoding="utf-8",
        )
        model = load_nodesets([source])

        output = export(
            model,
            set(model.nodes),
            tmp_path / "role-permissions-output.xml",
            validate=False,
            mark_namespace_subsets=False,
        )
        reloaded = load_nodesets([output])

        node = next(node for node in reloaded.iter_nodes() if node.browse_name.name == "Node")
        info = reloaded.models["http://vendor.example/model"]
        expected_id = ExpandedNodeId.parse("nsu=http://vendor.example/model;i=1")
        assert node.role_permissions[0].role_id == expected_id
        assert node.role_permissions[0].permissions == 2
        assert info.role_permissions[0].role_id == ExpandedNodeId.parse(
            "nsu=http://vendor.example/model;i=2"
        )
        assert info.role_permissions[0].permissions == 1
        assert info.access_restrictions == 4

    def test_definition_name_is_reindexed_by_its_own_namespace(self, tmp_path) -> None:
        source = tmp_path / "qualified-definition.xml"
        source.write_text(
            '<UANodeSet xmlns="http://opcfoundation.org/UA/2011/03/UANodeSet.xsd">'
            '<NamespaceUris><Uri>http://example.org/UA/Model/</Uri>'
            '<Uri>http://example.org/UA/Alpha/</Uri></NamespaceUris>'
            '<UADataType NodeId="ns=1;i=1" BrowseName="1:PayloadType">'
            '<Definition Name="2:Payload"/></UADataType></UANodeSet>',
            encoding="utf-8",
        )
        model = load_nodesets([source])

        output = export(
            model,
            set(model.nodes),
            tmp_path / "qualified-definition-output.xml",
            validate=False,
            mark_namespace_subsets=False,
        )
        root = root_of(output)
        datatype = next(element for element in root if element.tag.endswith("UADataType"))
        definition = next(element for element in datatype if element.tag.endswith("Definition"))
        reloaded = load_nodesets([output])
        actual = next(reloaded.iter_nodes())

        assert definition.get("Name") == "1:Payload"
        assert actual.definition.name == "Payload"
        assert actual.definition.name_namespace_uri == "http://example.org/UA/Alpha/"

    def test_data_type_field_metadata_round_trip(self, tmp_path) -> None:
        source = tmp_path / "field-metadata.xml"
        source.write_text(
            '<UANodeSet xmlns="http://opcfoundation.org/UA/2011/03/UANodeSet.xsd">'
            '<UADataType NodeId="i=1" BrowseName="PayloadType"><Definition Name="Payload">'
            '<Field Name="Choice" Value="7" IsOptional="true" AllowSubTypes="true" '
            'MaxStringLength="64" ValueRank="1" ArrayDimensions="8"/>'
            '</Definition></UADataType></UANodeSet>',
            encoding="utf-8",
        )
        model = load_nodesets([source])

        output = export(
            model,
            set(model.nodes),
            tmp_path / "field-metadata-output.xml",
            validate=False,
            mark_namespace_subsets=False,
        )
        reloaded = load_nodesets([output])
        datatype = next(reloaded.iter_nodes())
        enum_value = datatype.definition.enum_values[0]
        metadata = enum_value.metadata

        assert enum_value.value == 7
        assert metadata.value == 7
        assert metadata.is_optional is True
        assert metadata.allow_sub_types is True
        assert metadata.max_string_length == 64
        assert metadata.value_rank == 1
        assert metadata.array_dimensions == ("8",)

    def test_namespace_indexes_assigned_deterministically(self, tmp_path) -> None:
        model = load_nodesets([DATA / "ua_base.xml", DATA / "machinery.xml"])
        keep = set(FULL)
        first = export(model, keep, tmp_path / "a.xml").read_bytes()
        second = export(model, keep, tmp_path / "b.xml").read_bytes()
        assert first == second

    def test_ua_namespace_keeps_index_zero(self) -> None:
        assigner = NamespaceIndexAssigner(
            {UA_NS: Namespace(uri=UA_NS), Machinery_NS: Namespace(uri=Machinery_NS, alias="Machinery")}
        )
        assert assigner.index_of(UA_NS) == 0
        assert assigner.index_of(Machinery_NS) == 1

    def test_ua_namespace_is_not_listed_in_uri_table(self, tmp_path) -> None:
        model = load_nodesets([DATA / "ua_base.xml", DATA / "machinery.xml"])
        out = export(model, set(FULL), tmp_path / "full.xml")
        uris = [el.text for el in root_of(out).find(f"{{{NODESET_XML_NAMESPACE}}}NamespaceUris")]
        assert uris == ["http://opcfoundation.org/UA/Machinery/"]

    def test_model_table_survives(self, tmp_path) -> None:
        model = load_nodesets([DATA / "ua_base.xml", DATA / "machinery.xml"])
        out = export(model, set(FULL), tmp_path / "full.xml")
        text = out.read_text(encoding="utf-8")
        assert 'ModelUri="http://opcfoundation.org/UA/Machinery/"' in text
        assert "PublicationDate" in text
        assert '<RequiredModel ModelUri="http://opcfoundation.org/UA/"' in text
        assert "ModelName" not in text

    def test_used_reference_types_are_aliased(self, tmp_path) -> None:
        model = load_nodesets([DATA / "ua_base.xml", DATA / "machinery.xml"])
        out = export(model, set(FULL), tmp_path / "full.xml")
        text = out.read_text(encoding="utf-8")
        assert '<Alias Alias="HasSubtype">i=45</Alias>' in text
        assert '<Alias Alias="HasModellingRule">i=37</Alias>' in text

    def test_exported_document_parses_again(self, tmp_path) -> None:
        """Self-containedness: the reduced NodeSet is loadable on its own."""
        model = load_nodesets([DATA / "ua_base.xml", DATA / "machinery.xml"])
        keep = {n.node_id for n in model.iter_nodes() if n.browse_name.name != "UnrelatedType"}
        out = export(model, keep, tmp_path / "reduced.xml")
        reloaded = load_nodesets([out])
        assert reloaded.unresolved_targets() == []
        assert reloaded.node_count() == len(keep)

    def test_datatype_and_encoding_chain_survives_export(self, tmp_path) -> None:
        model = load_nodesets([DATA / "ua_base.xml", DATA / "machinery.xml"])
        out = export(model, set(FULL), tmp_path / "full.xml")
        reloaded = load_nodesets([out])
        job = reloaded.find_by_browse_name("JobDataType")[0]
        assert job.definition is not None
        assert [field.name for field in job.definition.fields] == ["JobId", "State", "Progress"]

    def test_modelling_rule_survives_as_a_reference(self, tmp_path) -> None:
        model = load_nodesets([DATA / "ua_base.xml", DATA / "machinery.xml"])
        out = export(model, set(FULL), tmp_path / "full.xml")
        root = root_of(out)
        rules = [
            ref.text
            for element in root
            if (element.get("BrowseName") or "").endswith("MachineDiagnostics")
            for ref in element.find(f"{{{NODESET_XML_NAMESPACE}}}References")
            if ref.get("ReferenceType") == "HasModellingRule"
        ]
        assert rules == ["i=80"]

    def test_export_closure_helper(self, tmp_path) -> None:
        from nodeset_linker.graph.engine import SemanticGraph
        from nodeset_linker.resolver.closure import DependencyResolver

        model = load_nodesets([DATA / "ua_base.xml", DATA / "machinery.xml"])
        graph = SemanticGraph.from_model(model)
        closure = DependencyResolver(graph).resolve(
            [n.node_id for n in model.find_by_browse_name("JobDataType")]
        )
        out = export_closure(model, closure, tmp_path / "closure.xml")
        assert out.exists()

    def test_export_refuses_incomplete_subset(self, tmp_path) -> None:
        """A hand-picked subset that breaks an inheritance chain is never written."""
        model = load_nodesets([DATA / "ua_base.xml", DATA / "machinery.xml"])
        keep = {n.node_id for n in model.iter_nodes() if n.browse_name.name == "UnrelatedMachineType"}
        with pytest.raises(ExportError, match="export blocked"):
            export(model, keep - {node_id(1000)}, tmp_path / "broken.xml")

    def test_reference_without_type_is_not_invented_as_has_component(self, tmp_path) -> None:
        """A reference that names no type is refused, not written as `ReferenceType="i=47"`."""
        target = UAObject(
            node_id=node_id(2200, Machinery_NS),
            browse_name=QualifiedName(name="Controller"),
            node_class=NodeClass.OBJECT,
            role=NodeRole.INSTANCE,
        )
        source = UAObject(
            node_id=node_id(2500, Machinery_NS),
            browse_name=QualifiedName(name="TypelessThing"),
            node_class=NodeClass.OBJECT,
            role=NodeRole.INSTANCE,
            references=[Reference(target=target.node_id)],
        )
        model = build_model([source, target])
        out = tmp_path / "typeless.xml"
        with pytest.raises(ExportError, match="no reference type"):
            export(model, {source.node_id, target.node_id}, out, validate=False)
        assert not out.exists()

    def test_safe_export_refuses_class_illegal_omissions(self, tmp_path) -> None:
        """A schema-valid document must not be produced by silently omitting source data."""
        stray = UAObject(
            node_id=node_id(31000, Machinery_NS),
            browse_name=QualifiedName(name="StrayValueObject"),
            node_class=NodeClass.OBJECT,
            role=NodeRole.INSTANCE,
            value_xml="<Value>oops</Value>",
            inverse_name="No",
        )
        reftype = UANode(
            node_id=node_id(31001, Machinery_NS),
            browse_name=QualifiedName(name="HasWorkDone"),
            node_class=NodeClass.REFERENCE_TYPE,
            role=NodeRole.BASE_TYPE,
            inverse_name="HasWorkDone_Inverse",
        )
        model = build_model([stray, reftype])
        output = tmp_path / "gated.xml"

        with pytest.raises(ExportError, match="class-illegal attributes would be omitted"):
            export(model, {stray.node_id, reftype.node_id}, output, validate=False)

        assert not output.exists()
        raw = NodeSetExporter(model, {stray.node_id, reftype.node_id})
        document = raw.build_document()
        assert raw.omitted
        assert b"<Value" not in document
        # The legal InverseName is still represented by the raw serializer.
        assert b"InverseName" in document

    def test_export_refuses_an_unwritable_reference_even_without_validation(self, tmp_path) -> None:
        """validate=False may skip the semantic pass, but it never writes a silently pruned file."""
        target = UAObject(
            node_id=node_id(31002, Machinery_NS),
            browse_name=QualifiedName(name="Gone"),
            node_class=NodeClass.OBJECT,
            role=NodeRole.INSTANCE,
        )
        source = UAObject(
            node_id=node_id(31003, Machinery_NS),
            browse_name=QualifiedName(name="Holder"),
            node_class=NodeClass.OBJECT,
            role=NodeRole.INSTANCE,
            references=[Reference(target=target.node_id, type_name="HasComponent")],
        )
        model = build_model([source, target])
        out = tmp_path / "dangling.xml"
        with pytest.raises(ExportError, match="cannot be written"):
            export(model, {source.node_id}, out, validate=False)
        assert not out.exists()

    def test_export_refuses_to_drop_a_definition_field_even_without_validation(
        self, tmp_path
    ) -> None:
        missing_type = node_id(31999, Machinery_NS)
        structure = UADataType(
            node_id=node_id(31009, Machinery_NS),
            browse_name=QualifiedName(name="Incomplete"),
            node_class=NodeClass.DATA_TYPE,
            role=NodeRole.STRUCTURE,
            definition=Definition(
                kind="Structure",
                fields=(StructureField(name="LostField", data_type=missing_type),),
            ),
        )
        out = tmp_path / "incomplete-definition.xml"
        with pytest.raises(ExportError, match="datatype field LostField"):
            export(build_model([structure]), {structure.node_id}, out, validate=False)
        assert not out.exists()

    def test_default_export_rejects_schema_invalid_attributes(self, tmp_path) -> None:
        node = UAObject(
            node_id=node_id(31010, Machinery_NS),
            browse_name=QualifiedName(name="InvalidMask"),
            node_class=NodeClass.OBJECT,
            role=NodeRole.INSTANCE,
            references=(Reference(target=node_id(58), type_name="HasTypeDefinition"),),
            attributes={"WriteMask": "not-a-number"},
        )
        out = tmp_path / "invalid-mask.xml"
        with pytest.raises(ExportError, match="not schema-valid"):
            export(build_model([node]), {node.node_id}, out)
        assert not out.exists()

    @pytest.mark.parametrize(
        ("value_xml", "message"),
        [
            (
                '<Value xmlns="http://opcfoundation.org/UA/2008/02/Types.xsd">'
                "<NodeId><Identifier>ns=2;i=99</Identifier></NodeId></Value>",
                "cannot be re-indexed",
            ),
            (
                '<Value xmlns="http://opcfoundation.org/UA/2008/02/Types.xsd">'
                "<QualifiedName><NamespaceIndex>2</NamespaceIndex><Name>Unknown</Name>"
                "</QualifiedName></Value>",
                "cannot be re-indexed",
            ),
        ],
    )
    def test_export_refuses_value_indexes_without_source_tables(
        self, tmp_path, value_xml: str, message: str
    ) -> None:
        variable = UANode(
            node_id=node_id(31011, Machinery_NS),
            browse_name=QualifiedName(name="UnresolvedValue"),
            node_class=NodeClass.VARIABLE,
            role=NodeRole.INSTANCE,
            attributes={"DataType": "i=12"},
            value_xml=value_xml,
        )
        out = tmp_path / "unresolved-value.xml"
        with pytest.raises(ExportError, match=message):
            export(
                build_model([variable]),
                {variable.node_id},
                out,
                validate=False,
                mark_namespace_subsets=False,
            )
        assert not out.exists()

    def test_split_document_without_a_declared_model_has_no_models_element(self, tmp_path) -> None:
        """A namespace whose source declared no ``Model`` gets no invented entry (§OPC 10000-6)."""
        vendor_ns = "http://vendor.example.org/"
        node = UAObject(
            node_id=node_id(4200, vendor_ns),
            browse_name=QualifiedName(name="PumpType"),
            node_class=NodeClass.OBJECT,
            role=NodeRole.INSTANCE,
        )
        model = build_model([node])  # domain objects declare no models
        exporter = NodeSetExporter(model, {node.node_id}, document_namespace=vendor_ns)
        out = exporter.write(tmp_path / "vendor.xml")
        xml = out.read_text(encoding="utf-8")
        assert "<Models" not in xml
        assert "<Model " not in xml
        assert vendor_ns in xml  # the namespace itself is still declared


    def test_raw_exporter_records_the_references_it_omits(self, tmp_path) -> None:
        """The low-level exporter may prune boundary links, but it says which ones."""
        target = UAObject(
            node_id=node_id(31004, Machinery_NS),
            browse_name=QualifiedName(name="Sibling"),
            node_class=NodeClass.OBJECT,
            role=NodeRole.INSTANCE,
        )
        source = UAObject(
            node_id=node_id(31005, Machinery_NS),
            browse_name=QualifiedName(name="Holder2"),
            node_class=NodeClass.OBJECT,
            role=NodeRole.INSTANCE,
            references=[Reference(target=target.node_id, type_name="HasComponent")],
        )
        model = build_model([source, target])
        exporter = NodeSetExporter(model, {source.node_id})
        exporter.write(tmp_path / "pruned.xml")
        assert len(exporter.dropped) == 1
        assert "31004" in exporter.dropped[0]

    def test_illegal_class_attributes_are_recorded_as_omitted(self, tmp_path) -> None:
        """A gated ``Value``/``InverseName`` is recorded instead of written silently."""
        stray = UAObject(
            node_id=node_id(31006, Machinery_NS),
            browse_name=QualifiedName(name="StrayAgain"),
            node_class=NodeClass.OBJECT,
            role=NodeRole.INSTANCE,
            value_xml="<Value>oops</Value>",
            inverse_name="No",
        )
        model = build_model([stray])
        exporter = NodeSetExporter(model, {stray.node_id})
        out = exporter.write(tmp_path / "omitted.xml")
        assert "<Value" not in out.read_text(encoding="utf-8")
        assert exporter.omitted == [
            "value of StrayAgain (Object)",
            "inverse name of StrayAgain (Object)",
        ]
        assert exporter.dropped == []

    def test_dropped_describes_the_last_build(self, tmp_path) -> None:
        """Rebuilding the same subset does not accumulate drop entries."""
        target = UAObject(
            node_id=node_id(31007, Machinery_NS),
            browse_name=QualifiedName(name="Sibling2"),
            node_class=NodeClass.OBJECT,
            role=NodeRole.INSTANCE,
        )
        source = UAObject(
            node_id=node_id(31008, Machinery_NS),
            browse_name=QualifiedName(name="Holder3"),
            node_class=NodeClass.OBJECT,
            role=NodeRole.INSTANCE,
            references=[Reference(target=target.node_id, type_name="HasComponent")],
        )
        model = build_model([source, target])
        exporter = NodeSetExporter(model, {source.node_id})
        exporter.write(tmp_path / "pruned-a.xml")
        assert len(exporter.dropped) == 1
        exporter.write(tmp_path / "pruned-b.xml")
        assert len(exporter.dropped) == 1  # reset per build, not accumulated

    def test_a_union_alternative_that_is_not_retained_is_a_drop(self, tmp_path) -> None:
        """A Union field whose datatype is missing is recorded, never written as a stub."""
        union = UADataType(
            node_id=node_id(3200, Machinery_NS),
            browse_name=QualifiedName(name="Choice"),
            node_class=NodeClass.DATA_TYPE,
            role=NodeRole.STRUCTURE,
            definition=Definition(
                kind="Union",
                union_alternatives=(
                    UnionAlternative(name="Idle", data_type=node_id(3201, Machinery_NS)),
                ),
            ),
        )
        model = build_model([union])
        exporter = NodeSetExporter(model, {union.node_id})
        exporter.write(tmp_path / "union.xml")
        assert len(exporter.dropped) == 1
        assert "union alternative Idle" in exporter.dropped[0]
        assert "3201" in exporter.dropped[0]
        # export() refuses rather than shipping a Union whose alternative vanished.
        out = tmp_path / "union-refused.xml"
        with pytest.raises(ExportError, match="union alternative Idle"):
            export(
                model, {union.node_id}, out, validate=False, mark_namespace_subsets=False
            )
        assert not out.exists()

    def test_union_and_optionset_definitions_round_trip(self, tmp_path) -> None:
        """Union alternatives and OptionSet bits are written, with their localized text."""
        alternative = UADataType(
            node_id=node_id(3201, Machinery_NS),
            browse_name=QualifiedName(name="IdleState"),
            node_class=NodeClass.DATA_TYPE,
            role=NodeRole.BASE_TYPE,
            references=(Reference(reference_type=node_id(45), type_name="HasSubtype", target=node_id(24), is_forward=False),),
        )
        choice = UADataType(
            node_id=node_id(3200, Machinery_NS),
            browse_name=QualifiedName(name="Choice"),
            node_class=NodeClass.DATA_TYPE,
            role=NodeRole.UNION,
            references=(
                Reference(
                    reference_type=node_id(45),
                    type_name="HasSubtype",
                    target=node_id(22),
                    is_forward=False,
                ),
            ),
            definition=Definition(
                kind="Union",
                fields=(StructureField(name="Idle", data_type=alternative.node_id),),
                union_alternatives=(
                    UnionAlternative(
                        name="Idle",
                        data_type=alternative.node_id,
                        display_names=(LocalizedText(text="Idle state", locale="en-US"),),
                        descriptions=(LocalizedText(text="No job running"),),
                    ),
                ),
            ),
        )
        bits = UADataType(
            node_id=node_id(3202, Machinery_NS),
            browse_name=QualifiedName(name="DiagnosticsFlag"),
            node_class=NodeClass.DATA_TYPE,
            role=NodeRole.OPTION_SET,
            references=(
                Reference(
                    reference_type=node_id(45),
                    type_name="HasSubtype",
                    target=node_id(7),
                    is_forward=False,
                ),
            ),
            definition=Definition(
                kind="OptionSet",
                option_set_values=(OptionSetValue(name="Running", value=1, display_name="Running"),),
            ),
        )
        structure_base = UADataType(
            node_id=node_id(22),
            browse_name=QualifiedName(name="Structure"),
            node_class=NodeClass.DATA_TYPE,
            role=NodeRole.BASE_TYPE,
            references=(Reference(reference_type=node_id(45), type_name="HasSubtype", target=node_id(24), is_forward=False),),
        )
        uint32_base = UADataType(
            node_id=node_id(7),
            browse_name=QualifiedName(name="UInt32"),
            node_class=NodeClass.DATA_TYPE,
            role=NodeRole.BASE_TYPE,
            references=(Reference(reference_type=node_id(45), type_name="HasSubtype", target=node_id(28), is_forward=False),),
        )
        uinteger_base = UADataType(
            node_id=node_id(28),
            browse_name=QualifiedName(name="UInteger"),
            node_class=NodeClass.DATA_TYPE,
            role=NodeRole.BASE_TYPE,
            references=(Reference(reference_type=node_id(45), type_name="HasSubtype", target=node_id(26), is_forward=False),),
        )
        number_base = UADataType(
            node_id=node_id(26),
            browse_name=QualifiedName(name="Number"),
            node_class=NodeClass.DATA_TYPE,
            role=NodeRole.BASE_TYPE,
            references=(Reference(reference_type=node_id(45), type_name="HasSubtype", target=node_id(24), is_forward=False),),
        )
        base_data_type = UADataType(
            node_id=node_id(24),
            browse_name=QualifiedName(name="BaseDataType"),
            node_class=NodeClass.DATA_TYPE,
            role=NodeRole.BASE_TYPE,
        )
        model = build_model(
            [alternative, choice, bits, structure_base, uint32_base, uinteger_base, number_base, base_data_type]
        )
        out = export(
            model,
            {
                alternative.node_id,
                choice.node_id,
                bits.node_id,
                structure_base.node_id,
                uint32_base.node_id,
                uinteger_base.node_id,
                number_base.node_id,
                base_data_type.node_id,
            },
            tmp_path / "union-optionset.xml",
        )
        xml = out.read_text(encoding="utf-8")
        assert 'IsUnion="true"' in xml
        assert 'IsOptionSet="true"' in xml
        assert 'DisplayName Locale="en-US">Idle state' in xml
        assert "<DisplayName>Running" in xml
        assert "<Description>No job running" in xml
        # export() validated the document and refused nothing: both members were written.
        root = xml_parse(out)
        fields = list(root.iter(f"{{{NODESET_XML_NAMESPACE}}}Field"))
        assert [el.get("Name") for el in fields] == ["Idle", "Running"]
        assert fields[0].get("DataType") is not None  # the alternative points at its datatype
        assert fields[1].get("Value") == "1"

    def test_a_foreign_reference_type_keeps_its_uri_and_server(self, tmp_path) -> None:
        """An id this document cannot index is written with `nsu=` and `svr=`, not an index."""
        foreign_type = ExpandedNodeId(
            identifier=NodeId.numeric_id(700),
            namespace_uri="http://vendor.example.org/ACME/",
            server_uri="http://vendor.example.org/srv/",
        )
        target = UAObject(
            node_id=node_id(3301, Machinery_NS),
            browse_name=QualifiedName(name="Managed"),
            role=NodeRole.INSTANCE,
        )
        holder = UAObject(
            node_id=node_id(3300, Machinery_NS),
            browse_name=QualifiedName(name="Holder"),
            role=NodeRole.INSTANCE,
            references=[
                Reference(
                    reference_type=foreign_type,
                    type_name="AcmeManagedBy",
                    target=target.node_id,
                    is_forward=True,
                )
            ],
        )
        model = build_model([holder, target])
        exporter = NodeSetExporter(model, {holder.node_id, target.node_id})
        xml = exporter.write(tmp_path / "foreign.xml").read_text(encoding="utf-8")
        assert "svr=1;nsu=http://vendor.example.org/ACME/;i=700" in xml
        assert "<ServerUris>" in xml  # the server the id points at is declared
        assert exporter.dropped == []  # the link survives: the URI names the target

    def test_exported_nodeids_use_new_indexes(self, tmp_path) -> None:
        model = load_nodesets([DATA / "ua_base.xml", DATA / "machinery.xml"])
        out = export(model, set(FULL), tmp_path / "full.xml")
        ids = node_ids(out)
        assert any(id_.startswith("ns=1;") for id_ in ids)
        assert any(not id_.startswith("ns=") for id_ in ids)  # namespace 0 needs no prefix

    def test_reduced_namespace_is_marked_as_subset(self, tmp_path) -> None:
        model = load_nodesets([DATA / "ua_base.xml", DATA / "machinery.xml"])
        out = export(model, set(REDUCED), tmp_path / "reduced.xml")
        assert subset_value(out) == "true"
        # Namespace 0 was not reduced, so its own flag stays false.
        assert subset_value(out, "i=15961") == "false"

    def test_unreduced_namespace_keeps_its_own_value(self, tmp_path) -> None:
        model = load_nodesets([DATA / "ua_base.xml", DATA / "machinery.xml"])
        out = export(model, set(FULL), tmp_path / "full.xml")
        assert subset_value(out) == "false"

    def test_subset_flag_is_not_invented_in_the_header(self, tmp_path) -> None:
        """Nothing outside the schema may appear: no custom element, no custom attribute."""
        model = load_nodesets([DATA / "ua_base.xml", DATA / "machinery.xml"])
        text = export(model, set(REDUCED), tmp_path / "reduced.xml").read_text(encoding="utf-8")
        assert "NamespaceMetadata Uri=" not in text
        assert "IsNamespaceSubset=" not in text
        assert "UriIndex" not in text
        assert "DefinitionType" not in text

    def test_export_can_leave_subset_marking_off(self, tmp_path) -> None:
        model = load_nodesets([DATA / "ua_base.xml", DATA / "machinery.xml"])
        out = export(model, set(REDUCED), tmp_path / "unmarked.xml", mark_namespace_subsets=False)
        assert subset_value(out) == "false"

    def test_write_creates_the_parent_directory_it_needs(self, tmp_path) -> None:
        model = load_nodesets([DATA / "ua_base.xml", DATA / "machinery.xml"])
        exporter = NodeSetExporter(model, set(REDUCED))
        out = exporter.write(tmp_path / "nested" / "deeper" / "reduced.xml")
        assert out.exists()

    def test_an_unassigned_namespace_is_refused_when_written(self) -> None:
        """An index is a contract: a namespace not in the table has no spelling here."""
        assigner = NamespaceIndexAssigner({Machinery_NS: Namespace(uri=Machinery_NS)})
        assert assigner.index_of(Machinery_NS) == 1
        with pytest.raises(ExportError, match="has no export index"):
            assigner.index_of("http://vendor.example.org/")

    def test_a_redundant_alias_is_not_written(self, tmp_path) -> None:
        """An alias that repeats the last URI segment adds nothing to the document."""
        vendor_ns = "http://vendor.example.org/Machinery/"
        node = UAObject(
            node_id=node_id(4300, vendor_ns),
            browse_name=QualifiedName(name="PumpType"),
            role=NodeRole.INSTANCE,
        )
        model = build_model([node])
        model.namespaces[vendor_ns] = Namespace(uri=vendor_ns, alias="Machinery")
        exporter = NodeSetExporter(model, {node.node_id}, document_namespace=vendor_ns)
        xml = exporter.write(tmp_path / "alias.xml").read_text(encoding="utf-8")
        assert 'Alias="Machinery"' not in xml
        assert vendor_ns in xml

    def test_a_reference_type_only_the_model_names_is_written_as_an_identifier(self, tmp_path) -> None:
        """No alias is invented for a reference type the document does not declare."""
        target = UAObject(node_id=node_id(4401, Machinery_NS), browse_name=QualifiedName(name="T"))
        holder = UAObject(
            node_id=node_id(4400, Machinery_NS),
            browse_name=QualifiedName(name="H"),
            references=[
                Reference(
                    reference_type=ExpandedNodeId(
                        identifier=NodeId.numeric_id(40), namespace_uri=Machinery_NS
                    ),
                    target=target.node_id,
                    is_forward=True,
                )
            ],
        )
        model = build_model([holder, target])
        out = export(
            model,
            {holder.node_id, target.node_id},
            tmp_path / "no-alias.xml",
            validate=False,
            mark_namespace_subsets=False,
        )
        xml = out.read_text(encoding="utf-8")
        assert 'ReferenceType="nsu=http://opcfoundation.org/UA/Machinery/;i=40"' in xml
        assert "HasComponent" not in xml  # nothing is invented from the numeric id alone

    def test_a_value_that_names_a_removed_datatype_is_refused(self, tmp_path) -> None:
        """A serialised value keeps its dependency: dropping the named type is a refusal."""
        variable = UANode(
            node_id=node_id(4500, Machinery_NS),
            browse_name=QualifiedName(name="StatusValue"),
            node_class=NodeClass.VARIABLE,
            role=NodeRole.INSTANCE,
            attributes={"DataType": "i=12"},
            value_xml=(
                f'<Value xmlns="{NODESET_XML_NAMESPACE}">'
                "<DataType><Identifier>i=4501</Identifier></DataType></Value>"
            ),
            value_identifiers=(("i=4501", node_id(4501, Machinery_NS)),),
        )
        out = tmp_path / "removed-dependency.xml"
        with pytest.raises(ExportError, match="was removed"):
            export(
                build_model([variable]),
                {variable.node_id},
                out,
                validate=False,
                mark_namespace_subsets=False,
            )
        assert not out.exists()

    def test_a_value_with_no_identifier_is_written_unchanged(self, tmp_path) -> None:
        """An empty NodeId wrapper carries nothing to re-index, so it is left alone."""
        variable = UANode(
            node_id=node_id(4600, Machinery_NS),
            browse_name=QualifiedName(name="EmptyValue"),
            node_class=NodeClass.VARIABLE,
            role=NodeRole.INSTANCE,
            attributes={"DataType": "i=12"},
            value_xml=(
                f'<Value xmlns="{NODESET_XML_NAMESPACE}">'
                "<ExpandedNodeId></ExpandedNodeId></Value>"
            ),
        )
        out = export(
            build_model([variable]),
            {variable.node_id},
            tmp_path / "empty-value.xml",
            validate=False,
            mark_namespace_subsets=False,
        )
        xml = out.read_text(encoding="utf-8")
        assert "<ExpandedNodeId" in xml

    def test_a_qualified_name_in_a_value_is_re_indexed(self, tmp_path) -> None:
        """The name's namespace index is re-written from the source table, not copied."""
        variable = UANode(
            node_id=node_id(4700, Machinery_NS),
            browse_name=QualifiedName(name="QualifiedValue"),
            node_class=NodeClass.VARIABLE,
            role=NodeRole.INSTANCE,
            attributes={"DataType": "i=12"},
            value_xml=(
                f'<Value xmlns="{NODESET_XML_NAMESPACE}">'
                "<QualifiedName><NamespaceIndex>2</NamespaceIndex><Name>JobId</Name>"
                "</QualifiedName></Value>"
            ),
            value_qualified_names=(("2", Machinery_NS),),
        )
        out = export(
            build_model([variable]),
            {variable.node_id},
            tmp_path / "qualified.xml",
            validate=False,
            mark_namespace_subsets=False,
        )
        xml = out.read_text(encoding="utf-8")
        assert "<NamespaceIndex>1</NamespaceIndex>" in xml
        assert "JobId" in xml

    def test_a_qualifier_without_a_namespace_index_is_left_alone(self, tmp_path) -> None:
        variable = UANode(
            node_id=node_id(4800, Machinery_NS),
            browse_name=QualifiedName(name="BareQualifier"),
            node_class=NodeClass.VARIABLE,
            role=NodeRole.INSTANCE,
            attributes={"DataType": "i=12"},
            value_xml=(
                f'<Value xmlns="{NODESET_XML_NAMESPACE}">'
                "<QualifiedName><Name>Name</Name></QualifiedName></Value>"
            ),
        )
        out = export(
            build_model([variable]),
            {variable.node_id},
            tmp_path / "bare-qualifier.xml",
            validate=False,
            mark_namespace_subsets=False,
        )
        xml = out.read_text(encoding="utf-8")
        assert "<NamespaceIndex" not in xml

    def test_translations_follow_the_node_class(self, tmp_path) -> None:
        """A variable may carry translations; any other class loses them as a recorded omission."""
        translation = "<Translation><Text>Pumpe</Text></Translation>"
        variable = UANode(
            node_id=node_id(4900, Machinery_NS),
            browse_name=QualifiedName(name="Pump"),
            node_class=NodeClass.VARIABLE,
            role=NodeRole.INSTANCE,
            translations_xml=(translation,),
        )
        object_node = UAObject(
            node_id=node_id(4901, Machinery_NS),
            browse_name=QualifiedName(name="PumpObject"),
            role=NodeRole.INSTANCE,
            translations_xml=(translation,),
        )
        model = build_model([variable, object_node])
        exporter = NodeSetExporter(model, {variable.node_id, object_node.node_id})
        xml = exporter.write(tmp_path / "translations.xml").read_text(encoding="utf-8")
        assert "Translation>" in xml
        assert "Pumpe" in xml
        assert exporter.omitted == ["translation of PumpObject (Object)"]

    def test_localized_inverse_names_are_written_without_a_plain_one(self, tmp_path) -> None:
        ref = UAReferenceType(
            node_id=node_id(5000, Machinery_NS),
            browse_name=QualifiedName(name="HasPumpStatus"),
            inverse_names=(LocalizedText(text="PumpStatusOf", locale="en-US"),),
        )
        model = build_model([ref])
        exporter = NodeSetExporter(model, {ref.node_id})
        xml = exporter.write(tmp_path / "inverse.xml").read_text(encoding="utf-8")
        assert 'InverseName Locale="en-US">PumpStatusOf' in xml
        assert exporter.omitted == []

    def test_a_definition_symbolic_name_survives(self, tmp_path) -> None:
        datatype = UADataType(
            node_id=node_id(5100, Machinery_NS),
            browse_name=QualifiedName(name="JobDataType"),
            definition=Definition(
                kind="Structure",
                symbolic_name="JobDataType_V2",
                fields=(StructureField(name="State", data_type=node_id(24, UA_NS)),),
            ),
        )
        model = build_model([datatype])
        exporter = NodeSetExporter(model, {datatype.node_id})
        xml = exporter.write(tmp_path / "symbolic.xml").read_text(encoding="utf-8")
        assert 'SymbolicName="JobDataType_V2"' in xml
