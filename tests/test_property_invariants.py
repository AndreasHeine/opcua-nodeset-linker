"""Property-based invariants of the semantic identity model.

The claim the diff layer rests on is that XML is never compared: identity is
`(namespaceUri, identifier, serverUri)`.  These properties exercise that claim on generated
documents — re-indexed, reordered and exported copies must diff as identical — rather than on one
hand-written pair per case.
"""

from __future__ import annotations

import os
import random
import re
from itertools import permutations
from pathlib import Path

from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from lxml.etree import tostring
from tests.conftest import DATA, UA_BASE

from nodeset_linker.diff import diff_models, markdown_text
from nodeset_linker.exporter.nodeset import NODESET_XML_NAMESPACE, export_closure
from nodeset_linker.graph.engine import SemanticGraph
from nodeset_linker.models.identifiers import ExpandedNodeId, NodeId, QualifiedName
from nodeset_linker.repository.model import SemanticModel, load_nodesets
from nodeset_linker.resolver.closure import Closure, DependencyResolver
from nodeset_linker.utils.xml import parse_xml

#: CI runs the matrix on three OSes and two Pythons, so the sample count is smaller there.
EXAMPLES = 40 if os.environ.get("CI") else 150
# ``tmp_path`` is not reset between generated inputs; each example rewrites the files it reads,
# so sharing one directory across the examples is deliberate.
PROPERTY = settings(
    max_examples=EXAMPLES,
    deadline=None,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)

NS_PATTERN = re.compile(r"<Uri>([^<]*)</Uri>")
INDEX_PATTERN = re.compile(r"\bns=(\d+)")
QUALIFIER_PATTERN = re.compile(r'BrowseName="(\d+):')
NODE_TAGS = frozenset(
    {
        "UAObject",
        "UAVariable",
        "UAMethod",
        "UAObjectType",
        "UAVariableType",
        "UADataType",
        "UAReferenceType",
        "UAView",
        "UAInterface",
    }
)


def model_uri(index: int) -> str:
    """A companion-model namespace URI, spelled the way the spec spells them (trailing slash)."""
    return f"http://example.org/UA/Model{index}/"


def generated_document(namespaces: list[str], ids: list[int]) -> str:
    """A standalone NodeSet whose ids and browse names are qualified by ``namespaces``.

    Each node points at the next one through a cross-namespace reference, so an identity
    comparison has to resolve more than the node's own namespace.  The namespace index of a node
    is its position modulo the number of declared namespaces, so the document always qualifies
    every id against a URI that the header declares.
    """
    entries = "\n".join(f"    <Uri>{namespace}</Uri>" for namespace in namespaces)
    bodies = []
    for position, number in enumerate(ids):
        # The table entries occupy indexes 1..N: index 0 is the OPC UA namespace in every document.
        index = position % len(namespaces) + 1
        target_position = (position + 1) % len(ids)
        target_index = target_position % len(namespaces) + 1
        bodies.append(
            f'  <UAVariable NodeId="ns={index};i={number}" BrowseName="{index}:V{number}"'
            ' DataType="Double">\n'
            f"    <DisplayName>V{number}</DisplayName>\n"
            "    <References>\n"
            '      <Reference ReferenceType="HasComponent">'
            f"ns={target_index};i={ids[target_position]}</Reference>\n"
            "    </References>\n"
            "  </UAVariable>"
        )
    header = (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        f'<UANodeSet xmlns="{NODESET_XML_NAMESPACE}">\n'
        f"  <NamespaceUris>\n{entries}\n  </NamespaceUris>\n"
    )
    return header + "\n".join(bodies) + "\n</UANodeSet>\n"


def reindexed(text: str, permutation: list[int]) -> str:
    """Rewrite a document with its namespace indexes reassigned by ``permutation``.

    ``permutation[i]`` is the index the URI formerly at index *i* now takes, so every ``ns=<n>``
    id and every qualified ``BrowseName`` qualifier moves together with the namespace table.
    """
    uris = NS_PATTERN.findall(text)
    indexes = list(range(1, len(uris) + 1))
    assert sorted(permutation) == indexes, "the permutation covers every declared index"

    # ``permutation[p]`` is the index the URI at table position *p* now takes, so the table is
    # rewritten by inverse: index ``p+1`` holds the URI whose new index is ``p+1``.
    uri_at_index = dict(zip(permutation, uris, strict=True))
    shielded = NS_PATTERN.sub(
        lambda match: f"<UriShield>{uri_at_index[uris.index(match.group(1)) + 1]}</UriShield>",
        text,
    )
    # A table entry at position *p* is spelled as index *p+1*, so the id pass shifts by one.
    shielded = INDEX_PATTERN.sub(
        lambda match: f"ns={permutation[int(match.group(1)) - 1]}", shielded
    )
    shielded = QUALIFIER_PATTERN.sub(
        lambda match: f'BrowseName="{permutation[int(match.group(1)) - 1]}:', shielded
    )
    return shielded.replace("<UriShield>", "<Uri>").replace("</UriShield>", "</Uri>")


def reordered(text: str, rng: random.Random, tmp_path: Path) -> str:
    """Shuffle the node elements of a document, leaving the header tables where they are."""
    document = parse_xml(write(tmp_path, "shuffle-source.xml", text))
    root = document.getroot()
    tables = [element for element in root if _local(element.tag) not in NODE_TAGS]
    nodes = [element for element in root if _local(element.tag) in NODE_TAGS]
    rng.shuffle(nodes)
    for element in list(root):
        root.remove(element)
    for element in tables + nodes:
        root.append(element)
    return tostring(document, encoding="UTF-8", xml_declaration=True).decode("utf-8")


def _local(tag: object) -> str:
    return str(tag).rsplit("}", 1)[-1]


def write(tmp_path: Path, name: str, text: str) -> Path:
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    return path


#: The declared namespaces occupy indexes 1..N; index 0 is the OPC UA namespace, which a
#: document never spells in its own table.
namespace_table = st.integers(min_value=2, max_value=3).map(
    lambda count: [model_uri(index) for index in range(1, count + 1)]
)
node_ids = st.lists(st.integers(min_value=1, max_value=400), min_size=3, max_size=8, unique=True)


class TestReindexedDocumentsDiffAsIdentical:
    @PROPERTY
    @given(ids=node_ids, declared=namespace_table)
    def test_a_namespace_reindex_reports_no_change(
        self, ids: list[int], declared: list[str], tmp_path: Path
    ) -> None:
        text = generated_document(declared, ids)
        original = load_nodesets([write(tmp_path, "original.xml", text)])
        for permutation in permutations(range(1, len(declared) + 1)):
            rewritten = write(tmp_path, "reindexed.xml", reindexed(text, list(permutation)))
            result = diff_models(original, load_nodesets([rewritten]))
            assert not result.added
            assert not result.removed
            assert not result.modified
            assert not result.renumbered, "identity is the URI, not the document-local index"
        unchanged = diff_models(original, load_nodesets([write(tmp_path, "again.xml", text)]))
        assert markdown_text(unchanged) == markdown_text(diff_models(original, original))

    @PROPERTY
    @given(ids=node_ids, declared=namespace_table)
    def test_a_reindex_streams_to_the_same_model(
        self, ids: list[int], declared: list[str], tmp_path: Path
    ) -> None:
        text = generated_document(declared, ids)
        rewritten = write(
            tmp_path, "swapped.xml", reindexed(text, list(reversed(range(1, len(declared) + 1))))
        )
        assert load_nodesets([rewritten], stream=True).nodes == load_nodesets([rewritten]).nodes

    @PROPERTY
    @given(ids=node_ids, declared=namespace_table)
    def test_a_reindex_keeps_cross_namespace_references_resolved(
        self, ids: list[int], declared: list[str], tmp_path: Path
    ) -> None:
        """The reference targets move with the table, so the dependency graph is unchanged."""
        text = generated_document(declared, ids)
        original = load_nodesets([write(tmp_path, "original.xml", text)])
        swapped = load_nodesets(
            [write(tmp_path, "swapped.xml", reindexed(text, list(reversed(range(1, len(declared) + 1)))))]
        )
        for node in original.iter_nodes():
            assert swapped.nodes[node.node_id].references == node.references


class TestReorderedDocumentsDiffAsIdentical:
    @PROPERTY
    @given(
        seed=st.integers(min_value=0, max_value=100_000),
        ids=node_ids,
        declared=namespace_table,
    )
    def test_node_order_is_not_a_difference(
        self, seed: int, ids: list[int], declared: list[str], tmp_path: Path
    ) -> None:
        text = generated_document(declared, ids)
        original = load_nodesets([write(tmp_path, "original.xml", text)])
        shuffled = write(tmp_path, "shuffled.xml", reordered(text, random.Random(seed), tmp_path))
        result = diff_models(original, load_nodesets([shuffled]))
        assert not result.added
        assert not result.removed
        assert not result.modified
        assert not result.renumbered

    @PROPERTY
    @given(seed=st.integers(min_value=0, max_value=100_000))
    def test_a_shuffled_fixture_streams_to_the_same_model(self, seed: int, tmp_path: Path) -> None:
        """The hand-written fixtures are shuffled too, so the claim holds on real documents."""
        shuffled = write(
            tmp_path, "shuffled.xml", reordered(UA_BASE.read_text(encoding="utf-8"), random.Random(seed), tmp_path)
        )
        assert load_nodesets([shuffled], stream=True).nodes == load_nodesets([UA_BASE]).nodes

    @PROPERTY
    @given(seed=st.integers(min_value=0, max_value=100_000))
    def test_a_shuffled_legacy_spelling_still_resolves_its_indexes(
        self, seed: int, tmp_path: Path
    ) -> None:
        legacy = DATA / "legacy_namespace.xml"
        shuffled = write(
            tmp_path, "legacy.xml", reordered(legacy.read_text(encoding="utf-8"), random.Random(seed), tmp_path)
        )
        assert load_nodesets([shuffled]).nodes == load_nodesets([legacy]).nodes


class TestClosureExportInvariants:
    @PROPERTY
    @given(seed=st.integers(min_value=0, max_value=100_000))
    def test_a_closure_export_ships_exactly_the_closure(self, seed: int, tmp_path: Path) -> None:
        model = load_nodesets([UA_BASE, DATA / "machinery.xml"])
        closure = _random_closure(model, random.Random(seed))
        out = export_closure(model, closure, tmp_path / "reduced.xml")
        result = diff_models(model, load_nodesets([out]))
        assert not result.added, "an export declares no node the closure did not retain"
        assert {entry.node_id for entry in result.removed} == {
            node.node_id for node in model.iter_nodes() if node.node_id not in closure.ids()
        }
        assert {entry.node_id for entry in result.modified} <= closure.ids()

    @PROPERTY
    @given(seed=st.integers(min_value=0, max_value=100_000))
    def test_a_closure_export_is_self_contained(self, seed: int, tmp_path: Path) -> None:
        """Every reference the written document names resolves inside the written document."""
        model = load_nodesets([UA_BASE, DATA / "machinery.xml"])
        closure = _random_closure(model, random.Random(seed))
        reduced = load_nodesets([export_closure(model, closure, tmp_path / "reduced.xml")])
        shipped = {node.node_id for node in reduced.iter_nodes()}
        for node in reduced.iter_nodes():
            for reference in node.references:
                assert reference.target in shipped, f"{node.node_id} -> {reference.target}"

    @PROPERTY
    @given(seed=st.integers(min_value=0, max_value=100_000))
    def test_reducing_an_exported_document_changes_nothing_it_kept(
        self, seed: int, tmp_path: Path
    ) -> None:
        """The reduced document is a model in its own right: re-exporting it changes nothing."""
        model = load_nodesets([UA_BASE, DATA / "machinery.xml"])
        closure = _random_closure(model, random.Random(seed))
        first = export_closure(model, closure, tmp_path / "first.xml")
        reduced = load_nodesets([first])
        roots = [node.node_id for node in reduced.iter_nodes()]
        second = export_closure(
            reduced,
            DependencyResolver(SemanticGraph.from_model(reduced)).resolve(roots),
            tmp_path / "second.xml",
        )
        result = diff_models(reduced, load_nodesets([second]))
        assert not result.added
        assert not result.removed
        assert not result.renumbered

    @PROPERTY
    @given(seed=st.integers(min_value=0, max_value=100_000))
    def test_the_same_closure_writes_the_same_bytes(self, seed: int, tmp_path: Path) -> None:
        """Export is deterministic: no dict-ordering or timestamp leaks into the artifact."""
        model = load_nodesets([UA_BASE, DATA / "machinery.xml"])
        closure = _random_closure(model, random.Random(seed))
        first = export_closure(model, closure, tmp_path / "a.xml").read_bytes()
        second = export_closure(model, closure, tmp_path / "b.xml").read_bytes()
        assert first == second


class TestIdentifierInvariants:
    @PROPERTY
    @given(
        number=st.integers(min_value=0, max_value=2**32 - 1),
        namespace=st.text(
            min_size=1, max_size=60, alphabet=st.characters(blacklist_categories=("Cs",))
        ),
    )
    def test_expanded_node_id_survives_its_xml_spelling(self, number: int, namespace: str) -> None:
        node_id = ExpandedNodeId(identifier=NodeId.numeric_id(number), namespace_uri=namespace)
        assert ExpandedNodeId.parse(node_id.as_xml()) == node_id

    @PROPERTY
    @given(
        index=st.integers(min_value=0, max_value=2**32 - 1),
        name=st.text(
            min_size=1, max_size=40, alphabet=st.characters(blacklist_categories=("Cs",))
        ),
    )
    def test_a_qualified_name_is_spelled_by_its_uri_never_its_index(
        self, index: int, name: str
    ) -> None:
        qualified = QualifiedName(
            name=name, namespace_index=index, namespace_uri="http://example.org/UA/X/"
        )
        assert str(qualified) == f"http://example.org/UA/X/:{name}"

    @PROPERTY
    @given(
        text=st.text(
            min_size=1, max_size=40, alphabet=st.characters(blacklist_categories=("Cs",))
        )
    )
    def test_a_string_identifier_keeps_its_value_verbatim(self, text: str) -> None:
        assert NodeId.parse(NodeId.string_id(text).as_xml()).value == text


def _random_closure(model: SemanticModel, rng: random.Random) -> Closure:
    """The dependency closure of a random non-empty set of roots."""
    graph = SemanticGraph.from_model(model)
    candidates: list[ExpandedNodeId] = [node.node_id for node in model.iter_nodes()]
    roots = rng.sample(candidates, k=max(1, rng.randint(1, min(6, len(candidates)))))
    return DependencyResolver(graph).resolve(roots)
