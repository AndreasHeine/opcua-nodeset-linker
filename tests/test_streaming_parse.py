"""Incremental parsing: the same model, the same hardening, a flat memory profile.

Streaming is a memory strategy, not a relaxation — so every test here compares the streamed
result with the document-wide one and re-checks the refusals (byte cap, unresolved entities,
wrong root, malformed XML) on the streaming path.
"""

from __future__ import annotations

import tracemalloc
from pathlib import Path
from types import SimpleNamespace

import pytest
from click.testing import CliRunner
from tests.conftest import LEGACY, MACHINERY, UA_BASE, UA_NS

from nodeset_linker.cli.main import main
from nodeset_linker.models.namespace import DocumentInfo
from nodeset_linker.models.node import UANode
from nodeset_linker.parser.nodeset import NodeSetParser, parse_nodeset
from nodeset_linker.ports import BundleSource, NodeSetSource, model_source
from nodeset_linker.repository.model import load_nodesets
from nodeset_linker.utils import xml as xml_module
from nodeset_linker.utils.errors import ParseError
from nodeset_linker.utils.xml import iter_root_children, parse_xml

REPO_ROOT = Path(__file__).resolve().parents[1]

STREAMED = """<?xml version="1.0" encoding="utf-8"?>
<UANodeSet xmlns="http://opcfoundation.org/UA/2011/03/UANodeSet.xsd">
  <UAObject NodeId="ns=1;i=5001" BrowseName="1:Streamed">
    <DisplayName>Streamed</DisplayName>
    <References>
      <Reference ReferenceType="HasComponent">ns=1;i=5002</Reference>
    </References>
  </UAObject>
  <UAVariable NodeId="ns=1;i=5002" BrowseName="1:Value" DataType="Double">
    <DisplayName>Value</DisplayName>
  </UAVariable>
  <NamespaceUris>
    <Uri>http://opcfoundation.org/UA/Streamed/</Uri>
  </NamespaceUris>
</UANodeSet>
"""


def both_ways(path: Path) -> tuple[list[UANode], DocumentInfo, list[UANode], DocumentInfo]:
    """(nodes, info) from the DOM parse followed by the same pair from the streamed parse."""
    dom_nodes, dom_info = parse_nodeset(path)
    stream_nodes, stream_info = parse_nodeset(path, stream=True)
    return dom_nodes, dom_info, stream_nodes, stream_info


class TestStreamedParseMatchesTheDomParse:
    @pytest.mark.parametrize("fixture", [UA_BASE, MACHINERY, LEGACY])
    def test_every_fixture_parses_to_the_same_objects_and_metadata(self, fixture: Path) -> None:
        dom_nodes, dom_info, stream_nodes, stream_info = both_ways(fixture)
        assert stream_nodes == dom_nodes
        assert stream_info == dom_info
        assert stream_nodes, "the fixture declares nodes at all"

    def test_a_document_with_nodes_before_the_header_tables_still_resolves_indices(
        self, tmp_path: Path
    ) -> None:
        """The header pass is independent of document order, so `ns=1` becomes the URI."""
        source = tmp_path / "unordered.xml"
        source.write_text(STREAMED, encoding="utf-8")
        nodes = parse_nodeset(source, stream=True)[0]
        assert [node.node_id.namespace_uri for node in nodes] == [
            "http://opcfoundation.org/UA/Streamed/",
            "http://opcfoundation.org/UA/Streamed/",
        ]
        assert nodes[0].references[0].target.namespace_uri == "http://opcfoundation.org/UA/Streamed/"

    def test_aliases_and_model_table_entries_survive_the_header_pass(
        self, tmp_path: Path
    ) -> None:
        source = tmp_path / "tables.xml"
        source.write_text(
            STREAMED.replace(
                "  <NamespaceUris>",
                '  <Aliases>\n    <Alias Name="HasComp" Target="i=40"/>\n  </Aliases>\n'
                '  <Models>\n    <ModelTableEntry Name="Streamed" Version="1.0.0"'
                ' NamespaceUri="http://opcfoundation.org/UA/Streamed/"/>\n  </Models>\n'
                "  <NamespaceUris>",
            ),
            encoding="utf-8",
        )
        _, dom_info, stream_nodes, stream_info = both_ways(source)
        assert stream_info.models == dom_info.models
        assert stream_info.namespaces == dom_info.namespaces
        assert stream_nodes == parse_nodeset(source)[0]

    def test_alias_table_entries_resolve_while_streaming(self, tmp_path: Path) -> None:
        """An alias in a reference type is resolved from the header pass, not the document tree."""
        source = tmp_path / "aliases.xml"
        source.write_text(
            STREAMED.replace(
                '<Reference ReferenceType="HasComponent">ns=1;i=5002</Reference>',
                '<Reference ReferenceType="HasComp">ns=1;i=5002</Reference>',
            ).replace(
                "  <NamespaceUris>",
                '  <Aliases>\n    <Alias Name="HasComp" Target="i=40"/>\n  </Aliases>\n'
                "  <NamespaceUris>",
            ),
            encoding="utf-8",
        )
        streamed = parse_nodeset(source, stream=True)[0]
        reference = streamed[0].references[0]
        assert reference == parse_nodeset(source)[0][0].references[0]
        assert reference.type_name == "HasComp"
        assert reference.target.identifier.value == "5002"

    def test_the_parser_class_exposes_the_streaming_entry_point(self, tmp_path: Path) -> None:
        source = tmp_path / "class.xml"
        source.write_text(STREAMED, encoding="utf-8")
        streamed = NodeSetParser.parse_stream(source)
        assert [node.node_id.as_xml() for node in streamed.nodes] == [
            "nsu=http://opcfoundation.org/UA/Streamed/;i=5001",
            "nsu=http://opcfoundation.org/UA/Streamed/;i=5002",
        ]
        assert streamed.source_path == str(source)


class TestHardeningStaysOnTheStreamingPath:
    def test_the_byte_cap_is_refused_before_reading(self, tmp_path: Path, monkeypatch) -> None:
        monkeypatch.setattr("nodeset_linker.utils.xml.MAX_XML_BYTES", 32)
        source = tmp_path / "large.xml"
        source.write_text(STREAMED, encoding="utf-8")
        with pytest.raises(ParseError, match="byte limit"):
            parse_nodeset(source, stream=True)

    def test_the_cap_is_enforced_while_reading_a_file_that_grew(
        self, tmp_path: Path, monkeypatch
    ) -> None:
        """The size check is a pre-check; the reader still refuses to hand over more bytes."""
        source = tmp_path / "grew.xml"
        source.write_text(STREAMED, encoding="utf-8")

        class SmallerThanItIs(Path):
            def stat(self, **kwargs: object) -> SimpleNamespace:
                return SimpleNamespace(st_size=0, st_mode=0o644)

        monkeypatch.setattr(xml_module, "Path", SmallerThanItIs)
        with pytest.raises(ParseError, match="while streaming XML"):
            list(iter_root_children(source, tags=("UAObject",), cap=32))

    def test_a_raised_cap_admits_a_document_the_default_refuses(
        self, tmp_path: Path, monkeypatch
    ) -> None:
        monkeypatch.setattr("nodeset_linker.utils.xml.MAX_XML_BYTES", 32)
        source = tmp_path / "raised.xml"
        source.write_text(STREAMED, encoding="utf-8")
        with pytest.raises(ParseError, match="byte limit"):
            parse_xml(source)
        assert len(parse_nodeset(source, stream=True, cap=4096)[0]) == 2

    def test_external_entities_are_not_expanded_while_streaming(self, tmp_path: Path) -> None:
        source = tmp_path / "entity.xml"
        source.write_text(
            '<?xml version="1.0"?>\n'
            '<!DOCTYPE UANodeSet [<!ENTITY bomb "">]>\n'
            '<UANodeSet xmlns="http://opcfoundation.org/UA/2011/03/UANodeSet.xsd">\n'
            '  <UAVariable NodeId="i=1" BrowseName="Bomb">\n'
            '    <DisplayName>&bomb;&bomb;</DisplayName>\n'
            "  </UAVariable>\n"
            "</UANodeSet>\n",
            encoding="utf-8",
        )
        nodes = parse_nodeset(source, stream=True)[0]
        assert len(nodes) == 1

    def test_a_wrong_root_element_is_rejected(self, tmp_path: Path) -> None:
        source = tmp_path / "wrong.xml"
        source.write_text("<NotANodeSet><UAObject NodeId='i=1'/></NotANodeSet>", encoding="utf-8")
        with pytest.raises(ParseError, match="expected UANodeSet"):
            parse_nodeset(source, stream=True)

    def test_malformed_xml_is_a_parse_error(self, tmp_path: Path) -> None:
        source = tmp_path / "broken.xml"
        source.write_text("<UANodeSet><UAObject NodeId='i=1'", encoding="utf-8")
        with pytest.raises(ParseError):
            parse_nodeset(source, stream=True)

    def test_a_missing_file_is_a_parse_error(self, tmp_path: Path) -> None:
        with pytest.raises(ParseError, match=r"missing\.xml"):
            parse_nodeset(tmp_path / "missing.xml", stream=True)

    def test_a_non_nodeset_root_tag_option_is_respected(self, tmp_path: Path) -> None:
        source = tmp_path / "schema.xml"
        source.write_text("<schema><item/><nested><inner/></nested></schema>", encoding="utf-8")
        assert [element.tag for element in iter_root_children(
            source, tags=("item",), root_tag="schema"
        )] == ["item"]
        with pytest.raises(ParseError, match="expected UANodeSet"):
            list(iter_root_children(source, tags=("item",)))

    def test_only_direct_children_of_the_root_are_yielded(self, tmp_path: Path) -> None:
        source = tmp_path / "nested.xml"
        source.write_text(STREAMED, encoding="utf-8")
        yielded = list(iter_root_children(source, tags=("UAObject", "UAVariable", "Reference")))
        assert [element.tag.rsplit("}", 1)[-1] for element in yielded] == [
            "UAObject",
            "UAVariable",
        ]

    def test_released_elements_are_cleared_as_the_stream_moves_on(
        self, tmp_path: Path
    ) -> None:
        """What keeps memory flat: an element is emptied once its consumer is done with it."""
        source = tmp_path / "release.xml"
        source.write_text(STREAMED, encoding="utf-8")
        stream = iter_root_children(source, tags=("UAObject", "UAVariable"), release=True)
        first = next(stream)
        assert first.find("{http://opcfoundation.org/UA/2011/03/UANodeSet.xsd}DisplayName") is not None
        next(stream)
        assert len(first) == 0
        assert first.getparent() is None

    def test_no_raw_lxml_parse_call_site_outside_the_xml_layer(self) -> None:
        """The hardening must stay unbypassable, so XML is only *parsed* in utils/xml.py.

        Schema validation may use lxml (`XMLSchema`), but a parsing entry point outside this
        module would read a document without the hardened options.
        """
        parsed_with = frozenset({"parse", "fromstring", "iterparse", "XMLParser", "make_parser"})
        offenders = []
        for path in sorted(REPO_ROOT.glob("src/nodeset_linker/**/*.py")):
            relative = path.relative_to(REPO_ROOT)
            if relative.as_posix() == "src/nodeset_linker/utils/xml.py":
                continue
            for line in path.read_text(encoding="utf-8").splitlines():
                if not (line.startswith("from lxml") or line.startswith("import lxml")):
                    continue
                names = line.split("import", 1)[-1]
                imported = {part.strip().removesuffix(" as *").split(" as ")[0] for part in names.split(",")}
                offenders.extend(
                    f"{relative}: {line}" for name in sorted(imported & parsed_with)
                )
        assert offenders == []


class TestLibrarySurfaceThreadsStreaming:
    def test_load_nodesets_streams_every_file_into_the_same_model(self) -> None:
        dom = load_nodesets([UA_BASE, MACHINERY])
        streamed = load_nodesets([UA_BASE, MACHINERY], stream=True)
        assert streamed.nodes == dom.nodes
        assert set(streamed.namespaces) == set(dom.namespaces)
        assert streamed.node_count() == dom.node_count()

    def test_merge_conflicts_are_recorded_while_streaming(self, tmp_path: Path) -> None:
        first = tmp_path / "first.xml"
        first.write_text(STREAMED, encoding="utf-8")
        second = tmp_path / "second.xml"
        second.write_text(
            STREAMED.replace(
                '<UAObject NodeId="ns=1;i=5001" BrowseName="1:Streamed">',
                '<UAObject NodeId="ns=1;i=5001" BrowseName="1:Renamed">',
            ),
            encoding="utf-8",
        )
        model = load_nodesets([first, second], tolerate_duplicates=True, stream=True)
        assert model.conflicts

    def test_a_nodeset_source_carries_the_streaming_choice(self) -> None:
        source = NodeSetSource([UA_BASE], "old", stream=True)
        assert source.load().node_count() == load_nodesets([UA_BASE]).node_count()
        assert source.stream is True

    def test_a_bundle_source_carries_the_streaming_choice(self, tmp_path: Path) -> None:
        bundle = tmp_path / "bundle"
        bundle.mkdir()
        (bundle / "ua.xml").write_text(STREAMED, encoding="utf-8")
        (bundle / "manifest.json").write_text(
            '{"export_mode": "split", "namespaces": [{"uri": "http://opcfoundation.org/'
            'UA/Streamed/", "output_file": "ua.xml"}]}',
            encoding="utf-8",
        )
        source = BundleSource(bundle, "bundle", stream=True)
        assert source.load().node_count() == 2
        assert model_source(bundle, "bundle", stream=True).load().node_count() == 2

    def test_the_default_source_reads_the_document_way(self) -> None:
        assert NodeSetSource([UA_BASE]).stream is False
        assert BundleSource(UA_BASE).stream is False


class TestCliStreamingOption:
    def test_diff_with_stream_reports_the_same_changes(self, tmp_path: Path) -> None:
        old = tmp_path / "old.xml"
        new = tmp_path / "new.xml"
        old.write_text(
            UA_BASE.read_text(encoding="utf-8").replace(
                "</UANodeSet>",
                '  <UAObjectType NodeId="ns=1;i=9000" BrowseName="1:Extra">\n'
                "    <DisplayName>Extra</DisplayName>\n"
                "  </UAObjectType>\n"
                "</UANodeSet>",
            ),
            encoding="utf-8",
        )
        new.write_text(UA_BASE.read_text(encoding="utf-8"), encoding="utf-8")
        plain = CliRunner().invoke(main, ["diff", str(old), str(new), "--json"])
        streamed = CliRunner().invoke(main, ["diff", str(old), str(new), "--json", "--stream"])
        assert streamed.exit_code == plain.exit_code
        assert streamed.stdout == plain.stdout

    def test_validate_and_stats_read_the_same_model_whether_streamed(self) -> None:
        """Streaming changes how the bytes are read, never what is reported."""
        plain_stats = CliRunner().invoke(main, ["stats", str(UA_BASE)])
        streamed_stats = CliRunner().invoke(main, ["stats", str(UA_BASE), "--stream"])
        assert streamed_stats.exit_code == plain_stats.exit_code
        assert streamed_stats.output == plain_stats.output

        plain_validate = CliRunner().invoke(main, ["validate", str(UA_BASE)])
        streamed_validate = CliRunner().invoke(main, ["validate", str(UA_BASE), "--stream"])
        assert streamed_validate.exit_code == plain_validate.exit_code
        assert streamed_validate.output == plain_validate.output

    def test_streaming_reports_an_oversized_input_as_a_parse_failure(
        self, tmp_path: Path, monkeypatch
    ) -> None:
        monkeypatch.setattr("nodeset_linker.utils.xml.MAX_XML_BYTES", 32)
        source = tmp_path / "big.xml"
        source.write_text(STREAMED, encoding="utf-8")
        result = CliRunner().invoke(main, ["stats", str(source), "--stream"])
        assert result.exit_code == 1
        assert "byte limit" in result.output

    def test_a_memory_flat_stream_beats_the_dom_parse(self, tmp_path: Path) -> None:
        """The point of streaming: nothing accumulates, so peak memory stays far below the file.

        Each node carries a long description; a DOM parse keeps all 4 MB of them in the tree,
        while the streamed parse empties each element once its consumer is done with it.
        """
        source = tmp_path / "many.xml"
        filler = "x" * 2000
        nodes = "\n".join(
            f'  <UAVariable NodeId="ns=1;i={index}" BrowseName="1:V{index}" DataType="Double">\n'
            f"    <DisplayName>V{index}</DisplayName>\n"
            f"    <Description>{filler}</Description>\n"
            "  </UAVariable>"
            for index in range(2000)
        )
        source.write_text(
            '<?xml version="1.0" encoding="utf-8"?>\n'
            '<UANodeSet xmlns="http://opcfoundation.org/UA/2011/03/UANodeSet.xsd">\n'
            "  <NamespaceUris>\n"
            f"    <Uri>{UA_NS}Streamed/</Uri>\n"
            "  </NamespaceUris>\n"
            f"{nodes}\n"
            "</UANodeSet>\n",
            encoding="utf-8",
        )
        size = source.stat().st_size
        assert size > 4 * 1024 * 1024

        def peak(read: object) -> int:
            tracemalloc.start()
            try:
                read()
                return tracemalloc.get_traced_memory()[1]
            finally:
                tracemalloc.stop()

        def streamed() -> None:
            for element in iter_root_children(source, tags=("UAVariable",), release=True):
                description = element.find(
                    "{http://opcfoundation.org/UA/2011/03/UANodeSet.xsd}Description"
                )
                assert description is not None and len(description.text or "") == 2000

        def retained_nodes() -> None:
            # The converted nodes are kept, so this is what a real parse costs.
            assert len(parse_nodeset(source, stream=True)[0]) == 2000

        assert peak(streamed) < size // 8, "released elements do not accumulate"
        assert peak(streamed) < peak(retained_nodes)
