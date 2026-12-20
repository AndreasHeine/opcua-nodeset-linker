"""Repository tests: merging documents into one semantic model."""

from __future__ import annotations

import json
from pathlib import Path

import jsonschema
import pytest
from tests.conftest import UA_NS, make_object, make_object_type

from nodeset_linker.models.identifiers import ExpandedNodeId, NodeId, QualifiedName
from nodeset_linker.models.namespace import Namespace
from nodeset_linker.models.node import Reference, UAReferenceType
from nodeset_linker.repository.bundle import bundle_files
from nodeset_linker.repository.model import (
    DuplicateNodeError,
    SemanticModel,
    build_model,
    load_nodesets,
)
from nodeset_linker.utils.errors import ParseError

OTHER = "http://example.com/Other/"
MANIFEST_SCHEMA = (
    Path(__file__).parent.parent / "src" / "nodeset_linker" / "data" / "split-manifest.schema.json"
)


class TestLoading:
    def test_merge_keeps_all_nodes(self, ua_base, machinery, merged_model) -> None:
        # Nothing is dropped when documents are merged: every node of both files survives.
        assert merged_model.node_count() == (
            load_nodesets([ua_base]).node_count() + load_nodesets([machinery]).node_count()
        )
        assert set(merged_model.namespaces) == {UA_NS, "http://opcfoundation.org/UA/Machinery/"}

    def test_identical_redeclaration_is_tolerated(self, ua_base, machinery) -> None:
        model = load_nodesets([ua_base, ua_base])
        assert model.node_count() == load_nodesets([ua_base]).node_count()

    def test_conflicting_declaration_is_reported(self, tmp_path) -> None:
        first = tmp_path / "a.xml"
        second = tmp_path / "b.xml"
        body = '<UANodeSet xmlns="http://opcfoundation.org/UA/"><UAObject NodeId="i=99" BrowseName="A"/>'
        first.write_text(body + "</UANodeSet>", encoding="utf-8")
        second.write_text(
            '<UANodeSet xmlns="http://opcfoundation.org/UA/">'
            '<UAVariable NodeId="i=99" BrowseName="B"/></UANodeSet>',
            encoding="utf-8",
        )
        with pytest.raises(DuplicateNodeError) as excinfo:
            load_nodesets([first, second])
        assert excinfo.value.node_id == ExpandedNodeId.parse("i=99")
        assert excinfo.value.paths == [str(first), str(second)]

    def test_conflict_names_only_the_documents_that_declared_the_identifier(self, tmp_path) -> None:
        # A bundle of namespace files merges many documents; only the two that declared the
        # identifier may be named, or the report blames an innocent file.
        first = tmp_path / "a.xml"
        second = tmp_path / "b.xml"
        innocent = tmp_path / "c.xml"
        first.write_text(
            '<UANodeSet xmlns="http://opcfoundation.org/UA/">'
            '<UAObject NodeId="i=99" BrowseName="A"/></UANodeSet>',
            encoding="utf-8",
        )
        second.write_text(
            '<UANodeSet xmlns="http://opcfoundation.org/UA/">'
            '<UAVariable NodeId="i=99" BrowseName="B"/></UANodeSet>',
            encoding="utf-8",
        )
        innocent.write_text(
            '<UANodeSet xmlns="http://opcfoundation.org/UA/">'
            '<UAObject NodeId="i=100" BrowseName="C"/></UANodeSet>',
            encoding="utf-8",
        )
        model = load_nodesets([first, second, innocent], tolerate_duplicates=True)
        assert len(model.conflicts) == 1
        conflict = model.conflicts[0]
        assert conflict.paths == (str(first), str(second))
        assert str(innocent) not in conflict.describe()

    def test_tolerant_merge_keeps_the_first_declaration_and_records_the_conflict(
        self, tmp_path
    ) -> None:
        # A release review needs the diff, not a crash: the conflict becomes a finding later.
        first = tmp_path / "a.xml"
        second = tmp_path / "b.xml"
        first.write_text(
            '<UANodeSet xmlns="http://opcfoundation.org/UA/">'
            '<UAObject NodeId="i=99" BrowseName="A"/></UANodeSet>',
            encoding="utf-8",
        )
        second.write_text(
            '<UANodeSet xmlns="http://opcfoundation.org/UA/">'
            '<UAVariable NodeId="i=99" BrowseName="B"/></UANodeSet>',
            encoding="utf-8",
        )
        model = load_nodesets([first, second], tolerate_duplicates=True)
        assert model.node_count() == 1
        assert model.nodes[ExpandedNodeId.parse("i=99")].browse_name.name == "A"
        assert len(model.conflicts) == 1
        conflict = model.conflicts[0]
        assert conflict.kept_source == str(first)
        assert conflict.rejected_source == str(second)
        assert "kept" in conflict.describe() and "dropped" in conflict.describe()

    def test_sources_record_which_document_contributed_a_node(self, ua_base, machinery) -> None:
        model = load_nodesets([ua_base, machinery])
        assert model.sources[ExpandedNodeId.parse("i=1002")] == str(ua_base)
        job_type = model.find_by_browse_name("JobDataType")[0]
        assert model.sources[job_type.node_id] == str(machinery)

    def test_unresolved_targets_are_reported(self, tmp_path) -> None:
        doc = tmp_path / "a.xml"
        doc.write_text(
            '<UANodeSet xmlns="http://opcfoundation.org/UA/">'
            '<UAObject NodeId="i=1" BrowseName="A">'
            '<References ReferenceType="HasComponent" TypeId="s=HasComponent" TargetId="i=404"/>'
            "</UAObject></UANodeSet>",
            encoding="utf-8",
        )
        model = load_nodesets([doc])
        assert model.unresolved_targets() == [(ExpandedNodeId.parse("i=1"), ExpandedNodeId.parse("i=404"))]

    def test_referenced_namespaces_detects_cross_namespace_use(self, merged_model) -> None:
        assert "http://opcfoundation.org/UA/Machinery/" in merged_model.referenced_namespaces()

    def test_lookup_helpers(self, merged_model) -> None:
        assert len(merged_model.find_by_browse_name("MachineType")) == 1
        assert len(merged_model.find_by_display_name("BaseDataType")) == 1
        assert merged_model.get(ExpandedNodeId.parse("i=1002")) is not None
        assert merged_model.get(ExpandedNodeId.parse("i=999999")) is None

    def test_nodes_in_namespace(self, merged_model) -> None:
        machinery_nodes = list(merged_model.nodes_in_namespace("http://opcfoundation.org/UA/Machinery/"))
        assert {n.browse_name.name for n in machinery_nodes} >= {"JobDataType", "StartJob"}


class TestSemanticDuplicateDetection:
    namespace = "http://example.org/UA/Merge/"

    @classmethod
    def document(cls, node: str) -> str:
        return (
            '<UANodeSet xmlns="http://opcfoundation.org/UA/2011/03/UANodeSet.xsd">'
            f"<NamespaceUris><Uri>{cls.namespace}</Uri></NamespaceUris>{node}</UANodeSet>"
        )

    @pytest.mark.parametrize(
        ("first_node", "second_node", "difference"),
        [
            (
                '<UAVariable NodeId="ns=1;i=99" BrowseName="1:Value" DataType="i=6"/>',
                '<UAVariable NodeId="ns=1;i=99" BrowseName="1:Value" DataType="i=12"/>',
                "DataType",
            ),
            (
                '<UAObject NodeId="ns=1;i=99" BrowseName="1:Thing" WriteMask="1"/>',
                '<UAObject NodeId="ns=1;i=99" BrowseName="1:Thing" WriteMask="2"/>',
                "Attribute WriteMask",
            ),
            (
                '<UAObject NodeId="ns=1;i=99" BrowseName="1:Thing">'
                '<References><Reference ReferenceType="HasComponent">ns=1;i=100</Reference>'
                '</References></UAObject>',
                '<UAObject NodeId="ns=1;i=99" BrowseName="1:Thing">'
                '<References><Reference ReferenceType="HasComponent">ns=1;i=101</Reference>'
                '</References></UAObject>',
                "References",
            ),
            (
                '<UAObject NodeId="ns=1;i=99" BrowseName="1:Thing"><References>'
                '<Reference ReferenceType="HasModellingRule">i=78</Reference>'
                '</References></UAObject>',
                '<UAObject NodeId="ns=1;i=99" BrowseName="1:Thing"><References>'
                '<Reference ReferenceType="HasModellingRule">i=80</Reference>'
                '</References></UAObject>',
                "ModellingRule",
            ),
            (
                '<UADataType NodeId="ns=1;i=99" BrowseName="1:Payload"><References>'
                '<Reference ReferenceType="HasSubtype" IsForward="false">i=22</Reference>'
                '</References><Definition Name="Payload"><Field Name="Value" DataType="i=6"/>'
                '</Definition></UADataType>',
                '<UADataType NodeId="ns=1;i=99" BrowseName="1:Payload"><References>'
                '<Reference ReferenceType="HasSubtype" IsForward="false">i=22</Reference>'
                '</References><Definition Name="Payload"><Field Name="Value" DataType="i=12"/>'
                '</Definition></UADataType>',
                "DataTypeDefinition",
            ),
            (
                '<UAVariable NodeId="ns=1;i=99" BrowseName="1:Value" DataType="i=6">'
                '<Value><Int32>1</Int32></Value></UAVariable>',
                '<UAVariable NodeId="ns=1;i=99" BrowseName="1:Value" DataType="i=6">'
                '<Value><Int32>2</Int32></Value></UAVariable>',
                "Value",
            ),
        ],
    )
    def test_every_semantic_area_difference_is_a_duplicate_conflict(
        self, tmp_path, first_node: str, second_node: str, difference: str
    ) -> None:
        first = tmp_path / "first.xml"
        second = tmp_path / "second.xml"
        first.write_text(self.document(first_node), encoding="utf-8")
        second.write_text(self.document(second_node), encoding="utf-8")

        with pytest.raises(DuplicateNodeError) as caught:
            load_nodesets([first, second])

        assert difference in caught.value.differences
        assert difference in str(caught.value)

    def test_explicit_schema_defaults_do_not_create_false_conflicts(self, tmp_path) -> None:
        first = tmp_path / "first.xml"
        second = tmp_path / "second.xml"
        first.write_text(
            self.document(
                '<UAVariable NodeId="ns=1;i=99" BrowseName="1:Value"/>'
            ),
            encoding="utf-8",
        )
        second.write_text(
            self.document(
                '<UAVariable NodeId="ns=1;i=99" BrowseName="1:Value" DataType="i=24" '
                'ValueRank="-1" ArrayDimensions=""/>'
            ),
            encoding="utf-8",
        )

        model = load_nodesets([first, second])

        assert not model.conflicts

    def test_explicit_definition_field_defaults_do_not_create_conflicts(self, tmp_path) -> None:
        first = tmp_path / "first.xml"
        second = tmp_path / "second.xml"
        first.write_text(
            self.document(
                '<UADataType NodeId="ns=1;i=99" BrowseName="1:Payload">'
                '<Definition Name="Payload"><Field Name="Value" DataType="i=6"/>'
                '</Definition></UADataType>'
            ),
            encoding="utf-8",
        )
        second.write_text(
            self.document(
                '<UADataType NodeId="ns=1;i=99" BrowseName="1:Payload">'
                '<Definition Name="Payload"><Field Name="Value" DataType="i=6" '
                'ValueRank="-1" ArrayDimensions="" MaxStringLength="0" '
                'AllowSubTypes="false"/></Definition></UADataType>'
            ),
            encoding="utf-8",
        )

        model = load_nodesets([first, second])

        assert not model.conflicts

    def test_namespace_reindexing_is_not_a_semantic_conflict(self, tmp_path) -> None:
        first = tmp_path / "first.xml"
        second = tmp_path / "second.xml"
        first.write_text(
            '<UANodeSet xmlns="http://opcfoundation.org/UA/2011/03/UANodeSet.xsd">'
            '<NamespaceUris><Uri>urn:filler</Uri><Uri>urn:model</Uri></NamespaceUris>'
            '<UAObject NodeId="ns=2;i=99" BrowseName="2:Thing"><References>'
            '<Reference ReferenceType="HasComponent">ns=2;i=100</Reference>'
            '</References></UAObject></UANodeSet>',
            encoding="utf-8",
        )
        second.write_text(
            '<UANodeSet xmlns="http://opcfoundation.org/UA/2011/03/UANodeSet.xsd">'
            '<NamespaceUris><Uri>urn:model</Uri><Uri>urn:filler</Uri></NamespaceUris>'
            '<UAObject NodeId="ns=1;i=99" BrowseName="1:Thing"><References>'
            '<Reference ReferenceType="HasComponent">ns=1;i=100</Reference>'
            '</References></UAObject></UANodeSet>',
            encoding="utf-8",
        )

        model = load_nodesets([first, second])

        assert not model.conflicts
        assert len(model.declarations[ExpandedNodeId.parse("nsu=urn:model;i=99")]) == 2

    def test_value_identifiers_and_qualified_names_compare_by_resolved_uri(self, tmp_path) -> None:
        first = tmp_path / "first.xml"
        second = tmp_path / "second.xml"
        first.write_text(
            '<UANodeSet xmlns="http://opcfoundation.org/UA/2011/03/UANodeSet.xsd">'
            '<NamespaceUris><Uri>urn:filler</Uri><Uri>urn:model</Uri></NamespaceUris>'
            '<UAVariable NodeId="ns=2;i=99" BrowseName="2:Value" DataType="i=12">'
            '<Value><ExtensionObject><TypeId><Identifier>ns=2;i=100</Identifier></TypeId>'
            '<Body><QualifiedName><NamespaceIndex>2</NamespaceIndex><Name>Sensor</Name>'
            '</QualifiedName></Body></ExtensionObject></Value></UAVariable></UANodeSet>',
            encoding="utf-8",
        )
        second.write_text(
            '<UANodeSet xmlns="http://opcfoundation.org/UA/2011/03/UANodeSet.xsd">'
            '<NamespaceUris><Uri>urn:model</Uri><Uri>urn:filler</Uri></NamespaceUris>'
            '<UAVariable NodeId="ns=1;i=99" BrowseName="1:Value" DataType="i=12">'
            '<Value><ExtensionObject><TypeId><Identifier>ns=1;i=100</Identifier></TypeId>'
            '<Body><QualifiedName><NamespaceIndex>1</NamespaceIndex><Name>Sensor</Name>'
            '</QualifiedName></Body></ExtensionObject></Value></UAVariable></UANodeSet>',
            encoding="utf-8",
        )

        model = load_nodesets([first, second])

        assert not model.conflicts

    def test_tolerated_conflict_reports_the_fields_that_were_dropped(self, tmp_path) -> None:
        first = tmp_path / "first.xml"
        second = tmp_path / "second.xml"
        first.write_text(
            self.document(
                '<UAVariable NodeId="ns=1;i=99" BrowseName="1:Value" DataType="i=6"/>'
            ),
            encoding="utf-8",
        )
        second.write_text(
            self.document(
                '<UAVariable NodeId="ns=1;i=99" BrowseName="1:Value" DataType="i=12"/>'
            ),
            encoding="utf-8",
        )

        model = load_nodesets([first, second], tolerate_duplicates=True)

        assert len(model.conflicts) == 1
        assert model.conflicts[0].differences == ("DataType",)
        assert "differing fields: DataType" in model.conflicts[0].describe()


class TestBuildModel:
    def test_build_from_domain_objects(self) -> None:
        model = build_model(
            [make_object("A", 1), make_object_type("T", 2)],
            namespaces={UA_NS: Namespace(uri=UA_NS, index_in_document=0)},
        )
        assert isinstance(model, SemanticModel)
        assert model.node_count() == 2

    def test_add_rejects_conflict(self) -> None:
        model = build_model([make_object("A", 1)])
        with pytest.raises(DuplicateNodeError):
            model.add(make_object_type("T", 1), "extra.xml")

    def test_add_tolerates_conflict_when_asked(self) -> None:
        model = build_model([make_object("A", 1)])
        model.add(make_object_type("T", 1), "extra.xml", tolerate=True)
        assert model.node_count() == 1
        assert [conflict.rejected_source for conflict in model.conflicts] == ["extra.xml"]

    def test_identity_never_uses_namespace_index(self) -> None:
        node_a = make_object("A", 5)
        same_id = ExpandedNodeId(identifier=NodeId.numeric_id(5), namespace_uri=UA_NS)
        assert node_a.node_id == same_id
        assert node_a.node_id != ExpandedNodeId(identifier=NodeId.numeric_id(5), namespace_uri=OTHER)
        assert QualifiedName(name="A", namespace_index=3).namespace_index == 3

    def test_ambiguous_reference_type_name_is_not_guessed(self, caplog) -> None:
        namespace_a = "urn:vendor:a"
        namespace_b = "urn:vendor:b"
        name = "HasSharedLink"
        reference_a = UAReferenceType(
            node_id=ExpandedNodeId.local(NodeId.numeric_id(10), namespace_a),
            browse_name=QualifiedName(name=name, namespace_uri=namespace_a),
        )
        reference_b = UAReferenceType(
            node_id=ExpandedNodeId.local(NodeId.numeric_id(10), namespace_b),
            browse_name=QualifiedName(name=name, namespace_uri=namespace_b),
        )
        source = make_object(
            "Source",
            20,
            refs=(Reference(target=ExpandedNodeId.parse("i=1"), type_name=name),),
        )
        caplog.set_level("WARNING", logger="nodeset_linker")

        model = build_model([reference_a, reference_b, source])

        unresolved = model.get(source.node_id)
        assert unresolved is not None
        assert unresolved.references[0].reference_type is None
        assert "ambiguous among" in caplog.text
        assert namespace_a in caplog.text and namespace_b in caplog.text

    def test_unique_reference_type_name_is_completed(self) -> None:
        namespace = "urn:vendor:only"
        reference_type = UAReferenceType(
            node_id=ExpandedNodeId.local(NodeId.numeric_id(10), namespace),
            browse_name=QualifiedName(name="HasSingleLink", namespace_uri=namespace),
        )
        source = make_object(
            "Source",
            20,
            refs=(
                Reference(target=ExpandedNodeId.parse("i=1"), type_name="HasSingleLink"),
            ),
        )

        model = build_model([reference_type, source])

        resolved = model.get(source.node_id)
        assert resolved is not None
        assert resolved.references[0].reference_type == reference_type.node_id


class TestBundleFiles:
    """Every manifest rejection path of `bundle_files`, at the library level.

    A bundle manifest is untrusted input that names files to read, so each rejection is a
    security boundary: an escape from the bundle directory, a duplicate entry or an
    incompatible `schema_version` must fail instead of being read.
    """

    @staticmethod
    def _bundle(tmp_path, entries: list[object], *, extra: dict[str, object] | None = None) -> Path:
        bundle = tmp_path / "bundle"
        bundle.mkdir(exist_ok=True)
        for name in ("Machinery.xml", "DI.xml"):
            (bundle / name).write_text(
                '<UANodeSet xmlns="http://opcfoundation.org/UA/">'
                '<UAObject NodeId="i=1" BrowseName="A"/></UANodeSet>',
                encoding="utf-8",
            )
        payload: dict[str, object] = {
            "schema_version": "1.0",
            "export_mode": "split",
            "namespaces": entries,
            "dependencies": {},
            "external_models": [],
            **(extra or {}),
        }
        (bundle / "manifest.json").write_text(json.dumps(payload), encoding="utf-8")
        return bundle

    def test_plain_file_is_not_a_bundle(self, tmp_path) -> None:
        document = tmp_path / "single.xml"
        document.write_text(
            '<UANodeSet xmlns="http://opcfoundation.org/UA/">'
            '<UAObject NodeId="i=1" BrowseName="A"/></UANodeSet>',
            encoding="utf-8",
        )
        assert bundle_files(document) == [document]

    def test_directory_without_manifest_is_reported(self, tmp_path) -> None:
        (tmp_path / "bundle").mkdir()
        with pytest.raises(ParseError) as excinfo:
            bundle_files(tmp_path / "bundle")
        assert "a bundle needs one" in str(excinfo.value)

    def test_manifest_that_is_not_json_is_reported(self, tmp_path) -> None:
        bundle = self._bundle(tmp_path, [])
        (bundle / "manifest.json").write_text("{ not json", encoding="utf-8")
        with pytest.raises(ParseError) as excinfo:
            bundle_files(bundle)
        assert "is not valid JSON" in str(excinfo.value)

    def test_manifest_must_be_a_json_object(self, tmp_path) -> None:
        bundle = self._bundle(tmp_path, [])
        (bundle / "manifest.json").write_text("[1, 2]", encoding="utf-8")
        with pytest.raises(ParseError) as excinfo:
            bundle_files(bundle)
        assert "must contain a JSON object" in str(excinfo.value)

    def test_unknown_schema_version_is_rejected(self, tmp_path) -> None:
        bundle = self._bundle(
            tmp_path, [{"uri": UA_NS, "output_file": "Machinery.xml"}],
            extra={"schema_version": "2.0"},
        )
        with pytest.raises(ParseError) as excinfo:
            bundle_files(bundle)
        assert "unsupported bundle manifest schema_version" in str(excinfo.value)

    def test_legacy_manifest_without_schema_version_still_loads(self, tmp_path) -> None:
        bundle = self._bundle(tmp_path, [{"uri": UA_NS, "output_file": "Machinery.xml"}])
        payload = json.loads((bundle / "manifest.json").read_text(encoding="utf-8"))
        del payload["schema_version"]
        (bundle / "manifest.json").write_text(json.dumps(payload), encoding="utf-8")
        assert bundle_files(bundle) == [bundle / "Machinery.xml"]

    def test_wrong_export_mode_is_rejected(self, tmp_path) -> None:
        bundle = self._bundle(
            tmp_path, [{"uri": UA_NS, "output_file": "Machinery.xml"}],
            extra={"export_mode": "merged"},
        )
        with pytest.raises(ParseError) as excinfo:
            bundle_files(bundle)
        assert "expected 'split'" in str(excinfo.value)

    def test_namespaces_must_be_an_array(self, tmp_path) -> None:
        bundle = self._bundle(tmp_path, [], extra={"namespaces": {"uri": UA_NS}})
        with pytest.raises(ParseError) as excinfo:
            bundle_files(bundle)
        assert "must contain a namespaces array" in str(excinfo.value)

    def test_namespace_entry_must_be_an_object(self, tmp_path) -> None:
        bundle = self._bundle(tmp_path, ["Machinery.xml"])
        with pytest.raises(ParseError) as excinfo:
            bundle_files(bundle)
        assert "namespace entry 0" in str(excinfo.value)

    def test_namespace_entry_needs_a_non_empty_output_file(self, tmp_path) -> None:
        for bad in ({}, {"output_file": ""}, {"output_file": "   "}, {"output_file": 7}):
            bundle = self._bundle(tmp_path, [bad])
            with pytest.raises(ParseError) as excinfo:
                bundle_files(bundle)
            assert "non-empty output_file" in str(excinfo.value)

    def test_entry_outside_the_bundle_is_rejected(self, tmp_path) -> None:
        outside = tmp_path / "elsewhere.xml"
        outside.write_text(
            '<UANodeSet xmlns="http://opcfoundation.org/UA/">'
            '<UAObject NodeId="i=1" BrowseName="A"/></UANodeSet>',
            encoding="utf-8",
        )
        bundle = self._bundle(tmp_path, [{"uri": UA_NS, "output_file": "../elsewhere.xml"}])
        with pytest.raises(ParseError) as excinfo:
            bundle_files(bundle)
        assert "lies outside the bundle" in str(excinfo.value)

    def test_entry_escape_through_a_symlink_is_rejected(self, tmp_path) -> None:
        # resolve() runs before the containment check, so a link inside the bundle that
        # points outside cannot smuggle a file in.
        outside = tmp_path / "elsewhere.xml"
        outside.write_text(
            '<UANodeSet xmlns="http://opcfoundation.org/UA/">'
            '<UAObject NodeId="i=1" BrowseName="A"/></UANodeSet>',
            encoding="utf-8",
        )
        bundle = self._bundle(tmp_path, [])
        link = bundle / "link.xml"
        try:
            link.symlink_to(outside)
        except OSError:  # platforms without symlink support: skip, the ../ case covers it
            pytest.skip("platform cannot create symlinks")
        self._bundle(tmp_path, [{"uri": UA_NS, "output_file": "link.xml"}])
        with pytest.raises(ParseError) as excinfo:
            bundle_files(bundle)
        assert "lies outside the bundle" in str(excinfo.value)

    def test_duplicate_entry_is_rejected(self, tmp_path) -> None:
        bundle = self._bundle(
            tmp_path,
            [
                {"uri": UA_NS, "output_file": "Machinery.xml"},
                {"uri": OTHER, "output_file": "./Machinery.xml"},
            ],
        )
        with pytest.raises(ParseError) as excinfo:
            bundle_files(bundle)
        assert "more than once" in str(excinfo.value)

    def test_empty_namespace_list_is_rejected(self, tmp_path) -> None:
        bundle = self._bundle(tmp_path, [])
        with pytest.raises(ParseError) as excinfo:
            bundle_files(bundle)
        assert "lists no namespace files" in str(excinfo.value)

    def test_missing_file_is_named(self, tmp_path) -> None:
        bundle = self._bundle(tmp_path, [{"uri": UA_NS, "output_file": "Gone.xml"}])
        with pytest.raises(ParseError) as excinfo:
            bundle_files(bundle)
        assert "names files that are not there" in str(excinfo.value)
        assert "Gone.xml" in str(excinfo.value)

    def test_manifest_file_itself_may_be_passed(self, tmp_path) -> None:
        bundle = self._bundle(tmp_path, [{"uri": UA_NS, "output_file": "Machinery.xml"}])
        assert bundle_files(bundle / "manifest.json") == [bundle / "Machinery.xml"]

    def test_reader_and_published_schema_agree(self, tmp_path) -> None:
        # The written manifest must satisfy the published JSON Schema, and a manifest the
        # schema rejects must also be refused by the reader — otherwise the two contract
        # definitions drift apart.
        schema = json.loads(MANIFEST_SCHEMA.read_text(encoding="utf-8"))
        good = self._bundle(tmp_path, [{"uri": UA_NS, "output_file": "Machinery.xml"}])
        payload = json.loads((good / "manifest.json").read_text(encoding="utf-8"))
        jsonschema.validate(payload, schema)
        assert bundle_files(good) == [good / "Machinery.xml"]

        for broken, marker in (
            ({"schema_version": "9.9"}, "unsupported bundle manifest schema_version"),
            ({"export_mode": "merged"}, "expected 'split'"),
        ):
            bundle = self._bundle(tmp_path, [{"uri": UA_NS, "output_file": "Machinery.xml"}],
                                  extra=broken)
            manifest_payload = json.loads((bundle / "manifest.json").read_text(encoding="utf-8"))
            with pytest.raises(jsonschema.ValidationError):
                jsonschema.validate(manifest_payload, schema)
            with pytest.raises(ParseError) as excinfo:
                bundle_files(bundle)
            assert marker in str(excinfo.value)

