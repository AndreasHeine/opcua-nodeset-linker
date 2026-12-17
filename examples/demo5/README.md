# Demo 5: Reduce the official Machinery companion model

This demo uses the repository's pinned [OPC Foundation UA-Nodeset submodule](../../UA-Nodeset/),
not the copies in `examples/nodesets/`. It selects the Machinery
`IMachineryEquipmentType` and its dependencies from the official Core, DI, IA and Machinery
NodeSets. The submodule commit pins the source files; updating that pin changes the demo inputs.

## Run from the repository root

Initialize the submodule and install the project (Python 3.12 or newer):

```powershell
git submodule update --init --recursive
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e ".[dev]" -c constraints.txt
$env:PYTHONIOENCODING = "utf-8"
```

Preview the selected root and its dependencies, then export and validate:

```powershell
nodeset-linker analyze examples/demo5/config.yaml
nodeset-linker link examples/demo5/config.yaml --output out/demo5.xml
nodeset-linker validate out/demo5.xml --schema tests/data/schema/UANodeSet.xsd
nodeset-linker stats out/demo5.xml
```

The output is generated locally in `out/`; it is not committed. The configuration loads Core
for dependency analysis but **externalizes** it: the export does not contain Core declarations,
and an importing consumer must provide a compatible Core model. DI and Machinery declarations
needed by the selection are shipped in reduced form. Validation accepts explicitly declared
external model references and reports warnings because Core was not loaded from the export; a
successful validation is not a guarantee of compatibility with every OPC UA server or stack.

## Automated integration test

The integration suite also exercises the [Companion Showcase](../companion-showcase/README.md),
including a server/client test. Install `.[dev,asyncua]` to run the complete suite locally.

CI checks the pinned source files against the repository's NodeSet XSD, validates the combined
source, reduces this demo configuration, and checks the output and streaming reload. It also runs
the official-NodeSet checker against local submodule files. To run the same checks locally:

```powershell
python -m pytest tests/integration/companion_models.py --no-cov -q -s
```

This explicit integration test is separate from the default, submodule-independent test suite. It
fails with an initialization hint when its required files are missing. It prints the source
versions and hashes via the checker; use `git submodule status UA-Nodeset` to see the revision.
When updating the submodule pin, review changed inputs and any new validation findings.

For the checker's standalone, non-externalized reduction and detailed report, run:

```powershell
python scripts/check_official_nodesets.py --submodule UA-Nodeset --dir scratch/companion-check
```

`--submodule` reads local files without downloading; `--dir` is the output directory. Without
`--submodule`, the script retains its original download mode and accepts `--ref` to pin a remote
revision. The two source options cannot be combined.
