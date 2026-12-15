"""Hostile XML corpora: everything an attacker can put in a NodeSet is refused or inert.

The refusals come from `utils/xml.py` — unresolved entity declarations, no DTD loading, no
network, a byte cap checked before parsing and while streaming, and libxml2's nesting-depth
limit.  Each case is checked on the document-wide path *and* the streaming path, plus the parser
and CLI entry points that consumers actually call, so a bypass cannot hide in one of them.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest
from click.testing import CliRunner
from lxml.etree import tostring
from tests.conftest import UA_BASE

from nodeset_linker.cli.main import main
from nodeset_linker.parser.nodeset import parse_nodeset
from nodeset_linker.repository.model import load_nodesets
from nodeset_linker.utils import xml as xml_module
from nodeset_linker.utils.errors import ParseError
from nodeset_linker.utils.xml import (
    MAX_XML_BYTES,
    SECURE_PARSER_OPTIONS,
    iter_root_children,
    parse_fragment,
    parse_xml,
)

CORE_NS = "http://opcfoundation.org/UA/2011/03/UANodeSet.xsd"
NODE = '  <UAVariable NodeId="i=7" BrowseName="V"><DisplayName>V</DisplayName></UAVariable>'


def document(body: str, *, prologue: str = "") -> str:
    """A NodeSet whose node section is *body*, optionally preceded by a DTD declaration."""
    return (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        f"{prologue}"
        f'<UANodeSet xmlns="{CORE_NS}">\n{body}\n</UANodeSet>\n'
    )


class TestEntityAttacks:
    def test_an_entity_bomb_is_never_expanded(self, tmp_path: Path) -> None:
        """A recursive entity definition stays a reference, so the payload never materialises."""
        payload = "a" * 40
        source = tmp_path / "bomb.xml"
        text = document(
            '  <UAVariable NodeId="i=7" BrowseName="V">'
            "<DisplayName>&f;</DisplayName></UAVariable>",
            prologue=(
                f'<!DOCTYPE UANodeSet [<!ENTITY e "{payload}">'
                f'<!ENTITY f "&e;&e;&e;&e;&e;&e;&e;&e;">]>\n'
            ),
        )
        source.write_text(text, encoding="utf-8")
        expanded = tostring(parse_xml(source).getroot())
        assert b"&f;" in expanded, "the entity stays unresolved instead of being expanded"
        assert payload.encode() not in expanded, "the payload never materialises"
        assert len(expanded) < len(text), "no expansion happened"
        assert parse_nodeset(source)[0] == parse_nodeset(source, stream=True)[0]

    def test_a_system_entity_does_not_read_a_local_file(self, tmp_path: Path) -> None:
        secret = tmp_path / "secret.txt"
        secret.write_text("TOP-SECRET-CONTENT", encoding="utf-8")
        source = tmp_path / "xxe.xml"
        source.write_text(
            document(
                '  <UAVariable NodeId="i=7" BrowseName="V">'
                "<DisplayName>&xxe;</DisplayName></UAVariable>",
                prologue=f'<!DOCTYPE UANodeSet [<!ENTITY xxe SYSTEM "{secret.as_uri()}">]>\n',
            ),
            encoding="utf-8",
        )
        serialized = tostring(parse_xml(source))
        assert b"TOP-SECRET" not in serialized, "the file was never read"
        assert b"&xxe;" in serialized, "the reference stays unresolved"
        # A fragment that references an entity it never declared is refused outright.
        with pytest.raises(ParseError) as caught:
            parse_fragment('<UAVariable DisplayName="&xxe;"/>')
        assert "Entity 'xxe' not defined" in str(caught.value)

    def test_an_external_dtd_is_not_fetched(self, tmp_path: Path) -> None:
        """`load_dtd=False` and `no_network=True` mean the declaration is inert, not retried."""
        source = tmp_path / "dtd.xml"
        source.write_text(
            document(NODE, prologue='<!DOCTYPE UANodeSet SYSTEM "http://127.0.0.1:9/x.dtd">\n'),
            encoding="utf-8",
        )
        assert parse_xml(source).getroot().tag.endswith("UANodeSet")
        assert list(iter_root_children(source, tags=("UAVariable",)))
        assert SECURE_PARSER_OPTIONS == {
            "resolve_entities": False,
            "load_dtd": False,
            "dtd_validation": False,
            "no_network": True,
        }

    def test_a_fragment_entity_declaration_is_inert(self) -> None:
        fragment = '<!DOCTYPE x [<!ENTITY e "SECRET">]><UAVariable DisplayName="&e;"/>'
        assert b"&e;" in tostring(parse_fragment(fragment))
        assert b"SECRET" not in tostring(parse_fragment(fragment))


class TestSizeAttacks:
    def test_a_document_above_the_cap_is_refused_before_parsing(self, tmp_path: Path) -> None:
        source = tmp_path / "large.xml"
        source.write_text(document("\n".join([NODE] * 400)), encoding="utf-8")
        assert source.stat().st_size > 4096
        with pytest.raises(ParseError) as caught:
            parse_xml(source, cap=2048)
        assert "exceed the 2048 byte limit" in str(caught.value)
        with pytest.raises(ParseError):
            list(iter_root_children(source, tags=("UAVariable",), cap=2048))

    def test_a_lowered_module_cap_is_honoured_by_both_readers(
        self, tmp_path: Path, monkeypatch
    ) -> None:
        """The cap is looked up when the call runs, so an embedder sizing its input is respected."""
        monkeypatch.setattr(xml_module, "MAX_XML_BYTES", 1024)
        source = tmp_path / "large.xml"
        source.write_text(document("\n".join([NODE] * 400)), encoding="utf-8")
        assert source.stat().st_size > xml_module.MAX_XML_BYTES
        with pytest.raises(ParseError):
            parse_xml(source)
        with pytest.raises(ParseError):
            list(iter_root_children(source, tags=("UAVariable",)))
        with pytest.raises(ParseError):
            parse_nodeset(source)
        with pytest.raises(ParseError):
            parse_nodeset(source, stream=True)

    def test_a_document_larger_than_it_claimed_is_refused_while_streaming(
        self, tmp_path: Path, monkeypatch
    ) -> None:
        """Streaming cannot be tricked by a size that is wrong at the time of the stat call."""

        class SmallerThanItIs(Path):
            def stat(self) -> SimpleNamespace:
                return SimpleNamespace(st_size=8)

        monkeypatch.setattr(xml_module, "Path", SmallerThanItIs)
        source = tmp_path / "lying.xml"
        source.write_text(document("\n".join([NODE] * 300)), encoding="utf-8")
        with pytest.raises(ParseError) as caught:
            list(iter_root_children(source, tags=("UAVariable",), cap=1024))
        assert "more than 1024 bytes while streaming XML" in str(caught.value)

    def test_a_generated_document_over_the_default_cap_never_reaches_the_parser(
        self, tmp_path: Path
    ) -> None:
        """The default cap is the public promise, so it is asserted on a real oversized file."""
        filler = "<UAVariable NodeId=\"i=1\"><Description>" + "x" * 1024 + "</Description></UAVariable>"
        source = tmp_path / "huge.xml"
        text = document("\n".join([filler] * (MAX_XML_BYTES // len(filler) + 2)))
        source.write_text(text, encoding="utf-8")
        assert source.stat().st_size > MAX_XML_BYTES
        with pytest.raises(ParseError):
            parse_xml(source)
        with pytest.raises(ParseError):
            load_nodesets([source])


class TestDepthAttacks:
    def test_deep_nesting_is_refused_by_both_readers(self, tmp_path: Path) -> None:
        """libxml2 stops at 256 levels; the refusal is a ParseError, not a stack overflow."""
        source = tmp_path / "deep.xml"
        source.write_text("<UANodeSet>" + "<A>" * 4000 + "</A>" * 4000, encoding="utf-8")
        with pytest.raises(ParseError) as caught:
            parse_xml(source)
        assert "Excessive depth" in str(caught.value)
        with pytest.raises(ParseError):
            list(iter_root_children(source, tags=("UAVariable",)))

    def test_nesting_a_node_actually_uses_still_parses(self, tmp_path: Path) -> None:
        """Fields and value bodies nest a few levels deep; that is legitimate, not hostile."""
        source = tmp_path / "nested.xml"
        source.write_text(
            document(
                '  <UAVariable NodeId="i=9" BrowseName="V" DataType="Double">\n'
                "    <DisplayName>V</DisplayName>\n"
                "    <Value>\n"
                "      <Array>\n"
                "        <Array><String>A</String></Array>\n"
                "        <Array><String>B</String></Array>\n"
                "      </Array>\n"
                "    </Value>\n"
                "  </UAVariable>"
            ),
            encoding="utf-8",
        )
        assert len(parse_nodeset(source)[0]) == 1
        assert len(parse_nodeset(source, stream=True)[0]) == 1


class TestMalformedDocuments:
    @pytest.mark.parametrize(
        ("name", "content"),
        [
            ("truncated.xml", f'<UANodeSet xmlns="{CORE_NS}">\n{NODE}'),
            ("garbage.xml", "\x00\x01\x02\xff\xfe not xml at all"),
            ("empty.xml", ""),
            ("tag-mismatch.xml", f'<UANodeSet xmlns="{CORE_NS}">\n{NODE}\n</UANodeSetx>\n'),
        ],
    )
    def test_malformed_input_is_a_parse_error_on_every_path(
        self, tmp_path: Path, name: str, content: str
    ) -> None:
        source = tmp_path / name
        source.write_text(content, encoding="utf-8")
        with pytest.raises(ParseError):
            parse_xml(source)
        with pytest.raises(ParseError):
            list(iter_root_children(source, tags=("UAVariable",)))
        with pytest.raises(ParseError):
            parse_nodeset(source)
        with pytest.raises(ParseError):
            parse_nodeset(source, stream=True)

    def test_a_wrong_root_element_is_named(self, tmp_path: Path) -> None:
        source = tmp_path / "wrong.xml"
        source.write_text(f'<Other xmlns="{CORE_NS}">\n{NODE}\n</Other>\n', encoding="utf-8")
        assert parse_xml(source).getroot().tag == f"{{{CORE_NS}}}Other"
        with pytest.raises(ParseError) as caught:
            list(iter_root_children(source, tags=("UAVariable",)))
        assert "root element" in str(caught.value)
        with pytest.raises(ParseError):
            parse_nodeset(source)

    def test_a_missing_file_is_a_parse_error_not_an_oserror(self, tmp_path: Path) -> None:
        missing = tmp_path / "absent.xml"
        with pytest.raises(ParseError):
            parse_xml(missing)
        with pytest.raises(ParseError):
            list(iter_root_children(missing, tags=("UAVariable",)))


class TestCliRefusals:
    def test_validate_names_a_hostile_document_as_a_parse_failure(self, tmp_path: Path) -> None:
        source = tmp_path / "hostile.xml"
        source.write_text("<UANodeSet>" + "<A>" * 4000 + "</A>" * 4000, encoding="utf-8")
        for flags in ([str(source)], [str(source), "--stream"]):
            result = CliRunner().invoke(main, ["validate", *flags])
            assert result.exit_code == 1
            assert "Excessive depth" in result.stdout

    def test_a_document_above_the_cap_fails_the_cli_with_or_without_streaming(
        self, tmp_path: Path, monkeypatch
    ) -> None:
        monkeypatch.setattr(xml_module, "MAX_XML_BYTES", 1024)
        source = tmp_path / "large.xml"
        source.write_text(document("\n".join([NODE] * 400)), encoding="utf-8")
        for flags in ([str(source)], [str(source), "--stream"]):
            result = CliRunner().invoke(main, ["stats", *flags])
            assert result.exit_code == 1
            assert "exceed the 1024 byte limit" in result.stdout

    def test_a_hostile_file_does_not_stop_a_good_one_in_the_same_run(self, tmp_path: Path) -> None:
        """A diff where only one side is hostile still reports the parse failure, not a crash."""
        hostile = tmp_path / "hostile.xml"
        hostile.write_text("<UANodeSet>" + "<A>" * 4000 + "</A>" * 4000, encoding="utf-8")
        result = CliRunner().invoke(main, ["diff", str(UA_BASE), str(hostile)])
        assert result.exit_code == 1
        assert "Excessive depth" in result.stdout
