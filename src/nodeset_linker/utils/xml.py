"""Hardened XML parsing — the one way this project reads XML.

lxml's default parser resolves entity definitions and loads DTDs, so a malicious NodeSet can
expand an entity bomb into memory before any validation gets a chance to stop it.  The parser here
keeps entity declarations unresolved, refuses external DTDs and network fetches, and caps the file
size before parsing.  Every reader — the NodeSet parser, the CLI schema check and the
official-nodeset script — goes through :func:`parse_xml` so the hardening cannot be bypassed by a
new call site.

:func:`iter_root_children` is the incremental twin: it streams the root element's children as they
close, so a large NodeSet is converted node by node instead of holding a full DOM tree in memory.
It uses the same parser options and enforces the byte cap *while reading*, which is what makes a
document larger than :data:`MAX_XML_BYTES` possible only when a caller raises the cap deliberately.
"""

from __future__ import annotations

from collections.abc import Iterator
from copy import deepcopy
from pathlib import Path
from typing import IO, Any

from lxml.etree import Element, XMLParser, XMLSyntaxError, fromstring, iterparse, parse

from nodeset_linker.utils.errors import ParseError

#: Largest file accepted as a NodeSet or schema.  The biggest official nodeset is
#: well under this; anything larger is treated as hostile input, not as a model.
MAX_XML_BYTES = 64 * 1024 * 1024

#: Entities stay unresolved, no DTD is loaded or validated, nothing fetches the network.
#: One dict feeds both the document-wide parser and the streaming one, so the hardening
#: cannot drift between them — `iterparse` takes the same options as `XMLParser`.
SECURE_PARSER_OPTIONS = {
    "resolve_entities": False,
    "load_dtd": False,
    "dtd_validation": False,
    "no_network": True,
}

SECURE_PARSER = XMLParser(**SECURE_PARSER_OPTIONS)


def local_name(tag: object) -> str:
    """The tag without its namespace URI — the name a NodeSet document is written with."""
    return str(tag).rsplit("}", 1)[-1]


def new_element(tag: str) -> Any:
    """An element outside any document, for assembling header tables from a stream."""
    return Element(tag)


def copy_element(element: Any) -> Any:
    """A detached deep copy, so a streamed header table survives the stream."""
    return deepcopy(element)


class _CappedReader:
    """A file wrapper that refuses to hand lxml more bytes than the cap allows."""

    def __init__(self, stream: IO[bytes], cap: int, label: str) -> None:
        self._stream = stream
        self._cap = cap
        self._label = label
        self._read = 0

    def read(self, size: int = -1) -> bytes:
        chunk = self._stream.read(size)
        self._read += len(chunk)
        if self._read > self._cap:
            raise ParseError(
                f"{self._label}: more than {self._cap} bytes while streaming XML"
            )
        return chunk


def parse_xml(path: Path | str, *, cap: int | None = None) -> Any:
    """Parse ``path`` with :data:`SECURE_PARSER`; raise ``ParseError`` above the size cap.

    The cap defaults to :data:`MAX_XML_BYTES` and is looked up when the call runs, so a caller
    that lowers the module constant (a test, or an embedder sizing its input) is respected.
    """
    limit = MAX_XML_BYTES if cap is None else cap
    file_path = Path(path)
    try:
        size = file_path.stat().st_size
    except OSError as exc:
        raise ParseError(f"{path}: {exc}") from exc
    if size > limit:
        raise ParseError(
            f"{path}: {size} bytes exceed the {limit} byte limit for XML documents"
        )
    try:
        return parse(str(file_path), parser=SECURE_PARSER)
    except XMLSyntaxError as exc:
        raise ParseError(f"{path}: {exc}") from exc


def iter_root_children(
    path: Path | str,
    *,
    tags: tuple[str, ...],
    root_tag: str | None = "UANodeSet",
    cap: int | None = None,
    release: bool = False,
) -> Iterator[Any]:
    """Yield the root's children whose local name is in ``tags``, as each one closes.

    ``root_tag`` rejects a document whose root is not the expected element; ``release`` clears and
    detaches a yielded element once the caller has consumed it, which is what keeps the memory flat
    over a large document.  The cap defaults to :data:`MAX_XML_BYTES` (looked up when the call runs)
    and is checked on every chunk read, so streaming never materialises more than ``cap`` bytes —
    the same refusal as :func:`parse_xml`, enforced as it goes.
    """
    limit = MAX_XML_BYTES if cap is None else cap
    file_path = Path(path)
    try:
        size = file_path.stat().st_size
    except OSError as exc:
        raise ParseError(f"{path}: {exc}") from exc
    if size > limit:
        raise ParseError(
            f"{path}: {size} bytes exceed the {limit} byte limit for XML documents"
        )
    with open(str(file_path), "rb") as handle:
        reader = _CappedReader(handle, limit, str(path))
        try:
            context = iterparse(reader, events=("end",), **SECURE_PARSER_OPTIONS)
            for _, element in context:
                parent = element.getparent()
                if parent is None:
                    if root_tag is not None and local_name(element.tag) != root_tag:
                        raise ParseError(
                            f"{path}: root element {element.tag!r}, expected {root_tag}"
                        )
                    continue
                if parent.getparent() is not None:
                    continue  # not a direct child of the root
                if local_name(element.tag) not in tags:
                    continue
                yield element
                if release:
                    element.clear()
                    parent.remove(element)
        except XMLSyntaxError as exc:
            raise ParseError(f"{path}: {exc}") from exc


def parse_fragment(text: str) -> Any:
    """Parse a serialized XML fragment with :data:`SECURE_PARSER`."""
    try:
        return fromstring(text, parser=SECURE_PARSER)
    except XMLSyntaxError as exc:
        raise ParseError(f"invalid XML fragment: {exc}") from exc
