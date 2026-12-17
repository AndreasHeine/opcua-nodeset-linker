# Companion models in practice: one machine, three questions

This walkthrough combines the existing [ShowCaseMachineTool instance](../nodesets/ShowCaseMachineTool.xml)
with companion NodeSets from the pinned [UA-Nodeset submodule](../../UA-Nodeset/). It covers:

1. Which type declarations does this instance need?
2. Can an OPC UA server import an export and can a client read it?
3. What might a Machinery model upgrade change for this consumer?

These are related but different checks: a NodeSet schema check, a semantic diff and a server
import do not constitute OPC UA or Companion Specification certification.

## Setup

Run from the repository root with Python 3.12 or newer:

```powershell
git submodule update --init --recursive
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e ".[dev,asyncua]" -c constraints.txt
$env:PYTHONIOENCODING = "utf-8"
```

The repository pins the submodule commit. For the snapshot used to prepare this walkthrough it
is `2173932ca3cf71d23488a0c3412e6beb2297683d`; use `git submodule status UA-Nodeset` to see
what your checkout actually uses. Review results again when changing the pin.

## 1. Reduce the companion models around a real instance

The selected root is the instance, not a standard type:

```text
ShowCaseMachineTool  nsu=http://umati.org/UA/ShowCaseMachineTool/;i=5003
  HasTypeDefinition
    MachineToolType  nsu=http://opcfoundation.org/UA/MachineTool/;i=13
  Identification → SerialNumber, ProductInstanceUri, ...
  Monitoring → Channel1, MachineTool, ...
```

[config.yaml](config.yaml) loads that instance plus Core, DI, IA, Machinery, Machinery Jobs,
ISA95 Job Control and MachineTool from the submodule. The selector uses a namespace URI because
an `ns=` index is local to one document. Analyze first; then export and validate:

```powershell
nodeset-linker analyze examples/companion-showcase/config.yaml
nodeset-linker explain examples/companion-showcase/config.yaml --node "nsu=http://opcfoundation.org/UA/MachineTool/;i=13"
nodeset-linker link examples/companion-showcase/config.yaml --output out/companion-showcase.xml
nodeset-linker validate out/companion-showcase.xml --schema tests/data/schema/UANodeSet.xsd
nodeset-linker stats out/companion-showcase.xml
```

For the snapshot above, analysis loads 7,221 nodes, retains 1,120, removes 624 non-external
nodes and leaves 5,477 Core nodes external. The reduction percentage is calculated over the
non-external input, **not** by counting the externally provided Core nodes as removed. The
numbers are observations for this root and snapshot, not general performance guarantees.

Core declarations are loaded for analysis but omitted from the export. An importer must provide
a compatible Core model; `RequiredModel` does not install it. Standalone validation may warn
that Core was not loaded. The source instance declares Machinery 1.04.0 and DI 1.04.0, whereas
this snapshot supplies Machinery 1.04.2 and DI 1.05.0. Passing the implemented semantic and XSD
checks is **not proof** that these model versions are compatible with every consumer.

The Machinery submodule README also documents a known issue in Machinery Jobs. The complete input
combination above passed the linker's current schema and semantic checks; that does not prove
that the upstream issue is resolved or that all specification rules are checked.

### Check instance hierarchies against companion types

Reduction and semantic validation do not prove that a server instance satisfies its loaded type
declarations. For a separate opt-in check, select the instance and load the companion context:

```powershell
nodeset-linker validate out/companion-showcase.xml `
  --instance-conformance `
  --instance "nsu=http://umati.org/UA/ShowCaseMachineTool/;i=5003" `
  --include-nested-instances `
  --context UA-Nodeset/Schema/Opc.Ua.NodeSet2.xml
```

Add other companion files with repeatable `--context` options when the instance hierarchy depends
on declarations not carried in the reduced output. `--include-nested-instances` also checks
reachable Objects and Variables against their own type definitions. In this showcase, the
`Equipment/Tools` object uses `ToolListType`, which declares `<Tool>` with
`OptionalPlaceholder` (`i=11508`): an optional placeholder does not require a `Tool12` child.
A matching child can still be checked against `ToolType` and its nested declarations.

A missing NodeSet or model dependency makes a result indeterminate rather than guessing that it
is wrong. Use `--assume-complete` only when the selected instance hierarchy and required
declarations are complete; it permits missing mandatory children to become violations. By default,
missing children are indeterminate findings. `--fail-on-indeterminate` makes such uncertainty fail
the command. Ordinary Variable attribute constraints and Method argument compatibility are outside
the current partial check.

In the pinned real showcase snapshot, nested checking is expected to reach 78 instances and 208
declaration checks with no violations or indeterminate findings. Counts are observations for this
pinned submodule snapshot, not stable performance or conformance guarantees.

### Split instead of merged

[config_split.yaml](config_split.yaml) uses the same sources and root, but writes namespace-owned
files and a manifest into a new, empty directory:

```powershell
nodeset-linker link examples/companion-showcase/config_split.yaml --output out/companion-showcase-split
nodeset-linker validate out/companion-showcase-split --schema tests/data/schema/UANodeSet.xsd
nodeset-linker stats out/companion-showcase-split
```

Choose a new or empty destination on each run. Each retained identity appears in a namespace file;
Core remains external. Cross-file references may be cyclic, so the manifest is not a guaranteed
sequential import order. This example does **not** demonstrate a server import of the split bundle.

**Known diff limitation:** comparing this merged output to the split bundle currently reports
spurious changes, including method-signature breaking findings, when namespace indexes inside
serialized values differ. Resolved dependencies and retained identities are checked in integration
tests, but full semantic equivalence is not yet established. Do not use this comparison as a
release gate; see `docs/semantic-diff.md` §5.2.

## 2. Read machine values from a server

The current submodule export requires Core 1.05.07. With the pinned asyncua 2.1.0, the initialized
server does not satisfy that requirement and correctly refuses the import. The demo does **not**
bypass or falsify the requirement.

To demonstrate a real import and client read today, use the repository's existing, older source
set from [demo1](../demo1/README.md), which the pinned asyncua server accepts:

```powershell
nodeset-linker link examples/demo1/config.yaml --output out/companion-server.xml
python examples/demo1/server.py --nodeset out/companion-server.xml --client-check
```

The short-lived loopback server imports that freshly generated file. An asyncua client browses
`Identification` and reads `SerialNumber` and `ProductInstanceUri`; expected values come from the
instance file. `--check-only` only checks import and the root without opening an endpoint. Without
those flags the demo server stays running on `127.0.0.1:4840` until interrupted.

The demo importer adapts asyncua's internal required-model check for models bundled in the same
file; external requirements are still checked. Automatic Python classes for custom datatypes are
disabled. The test proves the selected import, browse and reads with this stack/version, not
method behavior, custom datatype encoding, other stacks, or compatibility of the newer submodule
export. This local demo is not a production security configuration.

## 3. Review a real Machinery upgrade

The checked-in old Machinery file declares 1.04.0. Its Git blob is
`f605ae3ff6059c2ea23aa16398946cc5a06d9d8f`, identical to the official UA-Nodeset file at commit
`93b8dc6d7ab37b5975f3d28b6490e7ab49452601` (`Machinery-1.04.0-2025-07-01`). The pinned
submodule supplies 1.04.2. Verify the old file against the available submodule history with:

```powershell
git hash-object examples/nodesets/Opc.Ua.Machinery.NodeSet2.xml
git -C UA-Nodeset rev-parse 93b8dc6d7ab37b5975f3d28b6490e7ab49452601:Machinery/Opc.Ua.Machinery.NodeSet2.xml
```

A shallow submodule checkout may not contain the historical commit; fetch that commit or inspect
it in the official repository if the second command cannot resolve it. It is not necessary to
change the submodule checkout for the diff:

```powershell
nodeset-linker diff `
  examples/nodesets/Opc.Ua.Machinery.NodeSet2.xml `
  UA-Nodeset/Machinery/Opc.Ua.Machinery.NodeSet2.xml `
  --context UA-Nodeset/MachineTool/Opc.Ua.MachineTool.NodeSet2.xml `
  --context examples/nodesets/ShowCaseMachineTool.xml `
  --impact
```

For the pinned snapshot the tool reports a `BP-BrowseName-Immutable` finding for Machinery
`i=5049` (`OperationMode` → `MachineryOperationMode`) among other model changes. This is a
**review finding**, not independent confirmation that the Showcase application breaks. Context
extends the dependency graph; an impact count is potential graph reachability, not a count of
failed applications. Review the report and the applicable specification before using an upgrade
gate. Different releases or rules can change the findings.

The real files also exposed redundant inverse `FromState` and `HasInterface` declarations being
reported as removals although the corresponding forward relationship remained. Regression tests
cover these cases; neither files nor specification content were altered.

## Run the integration checks

```powershell
python -m pytest tests/integration/companion_models.py --no-cov -q -s -rx
```

CI initializes the pinned submodule and installs the pinned asyncua extra for this separate job.
The test validates the source and exports, checks selected identities and the server/client
roundtrip on the older model set, and checks the real Machinery reference-direction regression.
The merged/split semantic diff limitation is reported as an expected failure, not a passing
equivalence claim. The ordinary unit-test matrix does not require the submodule or asyncua.
