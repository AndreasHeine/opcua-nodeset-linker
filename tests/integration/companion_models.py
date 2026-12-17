"""Opt-in integration test against the pinned official UA-Nodeset submodule.

Run explicitly: pytest tests/integration/companion_models.py --no-cov -q
This filename is intentionally outside pytest's default test_*.py discovery.
"""

import subprocess
import sys
from collections import Counter
from pathlib import Path

import pytest
from lxml.etree import XMLSchema

from nodeset_linker.config.schema import load_config
from nodeset_linker.diff.engine import diff_models
from nodeset_linker.models.identifiers import ExpandedNodeId, NodeId
from nodeset_linker.models.node_class import ModellingRule
from nodeset_linker.pipeline import LinkerPipeline
from nodeset_linker.repository.bundle import bundle_files
from nodeset_linker.repository.model import load_nodesets
from nodeset_linker.utils.xml import parse_xml
from nodeset_linker.validator.instances import validate_instances
from nodeset_linker.validator.semantic import SemanticValidator

ROOT = Path(__file__).resolve().parents[2]
SCHEMA = ROOT / "tests/data/schema/UANodeSet.xsd"
CONFIG = ROOT / "examples/demo5/config.yaml"
CORE_URI = "http://opcfoundation.org/UA/"
MACHINERY_URI = "http://opcfoundation.org/UA/Machinery/"


def test_official_machinery_reduction(tmp_path: Path) -> None:
    """Validate complete inputs, then the actual demo export and streaming reload."""
    config = load_config(CONFIG)
    paths = [ROOT / path for path in config.nodesets]
    missing = [str(path) for path in paths if not path.is_file()]
    assert not missing, f"Missing UA-Nodeset files: {missing}. Run git submodule update --init."
    assert config.external == [CORE_URI]
    assert config.roots == [f"nodeid=nsu={MACHINERY_URI};i=1007"]

    schema = XMLSchema(parse_xml(SCHEMA))
    for path in paths:
        assert schema.validate(parse_xml(path)), f"{path}: {schema.error_log}"

    # The complete source is checked without external exceptions; a missing dependency
    # must not be hidden by treating an entire companion model as external.
    source = load_nodesets(paths)
    source_report = SemanticValidator(source).validate()
    assert source_report.ok, [str(finding) for finding in source_report.errors]

    output = tmp_path / "machinery.xml"
    config = config.model_copy(update={"nodesets": [str(path) for path in paths], "output": str(output)})
    result = LinkerPipeline(config).run()
    assert result.validation is not None and result.validation.ok
    assert result.external == frozenset({CORE_URI})
    assert schema.validate(parse_xml(output)), str(schema.error_log)

    reloaded = load_nodesets([output])
    report = SemanticValidator(reloaded, external=result.external).validate()
    assert report.ok, [str(finding) for finding in report.errors]
    assert set(reloaded.nodes) == result.retained
    assert 0 < len(result.retained) < source.node_count()
    roots = source.find_by_browse_name("IMachineryEquipmentType")
    root_ids = {node.node_id for node in roots if node.node_id.namespace == MACHINERY_URI}
    assert len(root_ids) == 1 and root_ids <= set(reloaded.nodes)
    assert all(node_id.namespace != CORE_URI for node_id in reloaded.nodes)

    # The consumer supplies Core. With it present, no reference target may be missing.
    with_core = load_nodesets([paths[0], output])
    assert not with_core.unresolved_targets()

    streamed = load_nodesets([output], stream=True)
    diff = diff_models(reloaded, streamed)
    assert diff.is_empty and not diff.namespaces and not diff.breaking and not diff.advisory


def test_showcase_with_official_companion_models(tmp_path: Path) -> None:
    """The real instance and seven pinned models link and reload without data loss."""
    config = load_config(ROOT / "examples/companion-showcase/config.yaml")
    paths = [ROOT / path for path in config.nodesets]
    missing = [str(path) for path in paths if not path.is_file()]
    assert not missing, f"Missing source files: {missing}. Run git submodule update --init."
    schema = XMLSchema(parse_xml(SCHEMA))
    for path in paths:
        assert schema.validate(parse_xml(path)), f"{path}: {schema.error_log}"
    source = load_nodesets(paths)
    source_report = SemanticValidator(source).validate()
    assert source_report.ok, [str(finding) for finding in source_report.errors]

    output = tmp_path / "showcase.xml"
    config = config.model_copy(update={"nodesets": [str(path) for path in paths], "output": str(output)})
    result = LinkerPipeline(config).run()
    assert schema.validate(parse_xml(output)), str(schema.error_log)
    reloaded = load_nodesets([output])
    report = SemanticValidator(reloaded, external=result.external).validate()
    assert report.ok, [str(finding) for finding in report.errors]
    assert set(reloaded.nodes) == result.retained
    assert result.external == frozenset({CORE_URI})
    showcase = "http://umati.org/UA/ShowCaseMachineTool/"
    for number in (5003, 5005, 6002, 6003):
        assert ExpandedNodeId(NodeId.numeric_id(number), showcase) in reloaded.nodes
    machine_type = ExpandedNodeId(NodeId.numeric_id(13), "http://opcfoundation.org/UA/MachineTool/")
    root_id = ExpandedNodeId(NodeId.numeric_id(5003), showcase)
    assert reloaded.nodes[root_id].type_definition == machine_type
    assert machine_type in reloaded.nodes
    assert not load_nodesets([paths[0], output]).unresolved_targets()

    # Companion declarations use the standard OptionalPlaceholder identifier. Check
    # the real type/instance hierarchy without turning that placeholder into a requirement.
    machine_tool_uri = "http://opcfoundation.org/UA/MachineTool/"
    placeholder_id = ExpandedNodeId(NodeId.numeric_id(98), machine_tool_uri)
    placeholder = source.get(placeholder_id)
    assert placeholder is not None
    assert placeholder.modelling_rule is ModellingRule.OPTIONAL_PLACEHOLDER
    tool_list_type = ExpandedNodeId(NodeId.numeric_id(44), machine_tool_uri)
    assert source.get(tool_list_type) is not None
    instance_report = validate_instances(source, [root_id], assume_complete=True, include_nested=True)
    assert instance_report.instances_checked == 78
    assert instance_report.checked == 208
    assert instance_report.ok
    assert instance_report.complete

    # The pinned asyncua Core is older than this snapshot's 1.05.07 requirement.
    # The demo importer must reject it rather than silently bypassing the version check.
    incompatible = subprocess.run(
        [sys.executable, str(ROOT / "examples/demo1/server.py"), "--nodeset", str(output),
         "--check-only"],
        cwd=ROOT, capture_output=True, text=True, encoding="utf-8", check=False, timeout=120,
    )
    assert incompatible.returncode != 0
    assert "Server doesn't satisfy required XML-Models" in incompatible.stderr

    split_config = load_config(ROOT / "examples/companion-showcase/config_split.yaml")
    assert split_config.nodesets == [str(path.relative_to(ROOT)).replace("\\", "/") for path in paths]
    assert split_config.roots == config.roots and split_config.external == config.external
    assert split_config.export is not None
    split_config = split_config.model_copy(update={
        "nodesets": [str(path) for path in paths],
        "export": split_config.export.model_copy(update={"directory": str(tmp_path / "split")}),
    })
    split_result = LinkerPipeline(split_config).run()
    assert split_result.retained == result.retained
    split_paths = bundle_files(tmp_path / "split", "input")
    for path in split_paths:
        assert schema.validate(parse_xml(path)), f"{path}: {schema.error_log}"
    split_model = load_nodesets(split_paths)
    split_report = SemanticValidator(split_model, external=split_result.external).validate()
    assert split_report.ok, [str(finding) for finding in split_report.errors]
    assert set(split_model.nodes) == set(reloaded.nodes)
    for node_id, merged_node in reloaded.nodes.items():
        split_node = split_model.nodes[node_id]
        assert merged_node.node_class == split_node.node_class
        assert merged_node.type_definition == split_node.type_definition
        assert Counter(
            (ref.reference_type, ref.target, ref.is_forward) for ref in merged_node.references
        ) == Counter(
            (ref.reference_type, ref.target, ref.is_forward) for ref in split_node.references
        )
        assert [target for _, target in merged_node.value_dependencies] == [
            target for _, target in split_node.value_dependencies
        ]
    diff = diff_models(reloaded, split_model)
    assert not diff.added and not diff.removed and not diff.renumbered
    # Known limitation: raw namespace indexes in values and method arguments are still
    # compared as text, despite their resolved identities matching above. Do not mask
    # unrelated changes or claim full semantic equivalence until that is fixed.
    allowed = {
        ("node", "value", None),
        ("node", "attributes", "ValueDependencies"),
        ("node", "attributes", "MethodDeclarationId"),
        ("method", "changed", "InputArguments"),
        ("method", "changed", "OutputArguments"),
    }
    assert all((c.area, c.kind, c.subject) in allowed for m in diff.modified for c in m.changes)


@pytest.mark.xfail(
    strict=True, raises=AssertionError,
    reason="merged/split diff compares document-local indexes inside values",
)
def test_showcase_merged_split_semantic_diff(tmp_path: Path) -> None:
    """Keep the desired full equivalence visible until value comparison is fixed."""
    merged = load_config(ROOT / "examples/companion-showcase/config.yaml")
    split = load_config(ROOT / "examples/companion-showcase/config_split.yaml")
    assert split.export is not None
    merged = merged.model_copy(update={
        "nodesets": [str(ROOT / path) for path in merged.nodesets],
        "output": str(tmp_path / "merged.xml"),
    })
    split = split.model_copy(update={
        "nodesets": [str(ROOT / path) for path in split.nodesets],
        "export": split.export.model_copy(update={"directory": str(tmp_path / "split")}),
    })
    LinkerPipeline(merged).run()
    LinkerPipeline(split).run()
    merged_model = load_nodesets([tmp_path / "merged.xml"])
    split_model = load_nodesets(bundle_files(tmp_path / "split", "input"))
    assert diff_models(merged_model, split_model).is_empty


def test_real_machinery_release_reference_directions() -> None:
    """The historical and pinned files encode the same relationships in different directions."""
    old = load_nodesets([ROOT / "examples/nodesets/Opc.Ua.Machinery.NodeSet2.xml"])
    new = load_nodesets([ROOT / "UA-Nodeset/Machinery/Opc.Ua.Machinery.NodeSet2.xml"])
    assert old.models[MACHINERY_URI].version == "1.04.0"
    assert new.models[MACHINERY_URI].version == "1.04.2"
    diff = diff_models(old, new)
    assert not any(
        item.rule_id == "BP-Reference-Removed" and "FromState" in item.reason
        for item in diff.breaking
    )
    assert not any(item.rule_id == "BP-Interface-Removed" for item in diff.breaking)
    assert any(
        item.rule_id == "BP-BrowseName-Immutable" and item.node_id.identifier.numeric == 5049
        for item in diff.breaking
    )


def test_existing_showcase_import_and_client(tmp_path: Path) -> None:
    """Use the compatible older input set: the pinned submodule requires newer Core."""
    config = load_config(ROOT / "examples/demo1/config.yaml")
    output = tmp_path / "showcase.xml"
    config = config.model_copy(update={
        "nodesets": [str(ROOT / path) for path in config.nodesets], "output": str(output)
    })
    LinkerPipeline(config).run()
    result = subprocess.run(
        [sys.executable, str(ROOT / "examples/demo1/server.py"), "--nodeset", str(output),
         "--client-check"],
        cwd=ROOT, capture_output=True, text=True, encoding="utf-8", check=False, timeout=120,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "Client read SerialNumber: 20240301-4711" in result.stdout
    assert "Client read ProductInstanceUri: https://umati.org/UA/instance/" in result.stdout


def test_official_check_script_uses_submodule(tmp_path: Path) -> None:
    """The manual checker also runs offline and reports source hashes and versions."""
    result = subprocess.run(
        [
            sys.executable,
            str(ROOT / "scripts/check_official_nodesets.py"),
            "--submodule",
            str(ROOT / "UA-Nodeset"),
            "--dir",
            str(tmp_path),
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    print(result.stdout)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "source: local UA-Nodeset" in result.stdout
    assert result.stdout.count("sha256") == 4
    assert "source semantics: 0 error(s)" in result.stdout
    assert "written-file semantics: 0 error(s)" in result.stdout
    assert result.stdout.rstrip().endswith("PASS")
