# Semantic diff

- Old: `examples/demo3/original.xml`
- New: `examples/demo3/modified.xml`

> Inputs were not semantically validated; use --validate to enforce it.

> Release review: 2 breaking finding(s) require review before reuse.

## Summary
- nodes: 1110 → 1110
- added: 0   removed: 0   modified: 4
- renumbered: 1
- breaking: 2
- release verdict: breaking changes require review
- total impact: 78 nodes

## Breaking changes
- **ProductInstanceUri [i=6002]: DataType: String (i=12) → Double (i=11)**
  - BP-DataType-Immutable: The DataType of a published Variable or InstanceDeclaration shall not change (§3.2.12): readers decode the value with the old type.
  - affects: 77 nodes
- **ControlIdentifier1 [i=6302]: identifier moved: i=6022 → i=6302**
  - BP-NodeId-Immutable: The NodeId of a published node changed (§3.2.17): identifiers shall not change, and a consumer that resolves the node by identifier now reaches nothing or the wrong node. Add new identifiers instead of renumbering, and publish a new namespace for a breaking change (§11.3).
  - affects: 77 nodes

## Modified nodes
- **Id [Variable, ns=ShowCaseMachineTool, i=6008]**
  - Instance value changed (use --show-values for old/new XML)
  - impact: 53 nodes
- **Id [Variable, ns=ShowCaseMachineTool, i=6011]**
  - Instance value changed (use --show-values for old/new XML)
  - impact: 53 nodes
- **Id [Variable, ns=ShowCaseMachineTool, i=6013]**
  - Instance value changed (use --show-values for old/new XML)
  - impact: 53 nodes
- **ProductInstanceUri [Variable, ns=ShowCaseMachineTool, i=6002]**
  - DataType: String (i=12) → Double (i=11)
  - impact: 52 nodes

## Renumbered nodes
- **ControlIdentifier1 [Variable, ns=ShowCaseMachineTool]: i=6022 → i=6302**
  - impact: 52 nodes

## Namespace changes
- **ShowCaseMachineTool (http://umati.org/UA/ShowCaseMachineTool/)**
  - nodes: 86 → 86
  - references: 260 → 260
  - datatypes: 0 → 0
  - Version: 1.03.0 → 1.04.0
  - PublicationDate: 2026-01-30T12:22:50Z → 2026-02-15T09:00:00Z
  - RequiredModel: http://opcfoundation.org/UA/, http://opcfoundation.org/UA/DI/, http://opcfoundation.org/UA/IA/, http://opcfoundation.org/UA/ISA95-JOBCONTROL_V2/, http://opcfoundation.org/UA/MachineTool/, http://opcfoundation.org/UA/Machinery/, http://opcfoundation.org/UA/Machinery/Jobs/ → http://opcfoundation.org/UA/, http://opcfoundation.org/UA/DI/, http://opcfoundation.org/UA/IA/, http://opcfoundation.org/UA/MachineTool/, http://opcfoundation.org/UA/Machinery/
  - RequiredModel version: - 2.0.0 (http://opcfoundation.org/UA/ISA95-JOBCONTROL_V2/)
  - RequiredModel version: - 1.0.1 (http://opcfoundation.org/UA/Machinery/Jobs/)

## Impact
- total impact: 78 nodes
- impact namespaces: ShowCaseMachineTool 78
