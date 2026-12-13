"""Failure paths and hardening guarantees for the single XML entry point."""

from __future__ import annotations

from pathlib import Path

import pytest
from lxml import etree

from nodeset_linker.utils.errors import ParseError
from nodeset_linker.utils.xml import parse_fragment, parse_xml


def test_parse_xml_reports_a_missing_file_as_parse_error(tmp_path: Path) -> None:
    with pytest.raises(ParseError, match=r"missing\.xml"):
        parse_xml(tmp_path / "missing.xml")


def test_parse_fragment_reports_malformed_xml_as_parse_error() -> None:
    with pytest.raises(ParseError, match="invalid XML fragment"):
        parse_fragment("<Value><Int32>not closed</Value>")


def test_external_dtd_is_not_loaded_or_used_to_expand_entities(tmp_path: Path) -> None:
    source = tmp_path / "external-dtd.xml"
    source.write_text(
        '<!DOCTYPE root SYSTEM "http://127.0.0.1:9/not-loaded.dtd">'
        "<root>&external;</root>",
        encoding="utf-8",
    )

    document = parse_xml(source)

    assert document.docinfo.system_url == "http://127.0.0.1:9/not-loaded.dtd"
    assert b"&external;" in etree.tostring(document)
