# Semantic diff

- Old: `examples/demo4/original.xml`
- New: `examples/demo4/modified.xml`

> Inputs were not semantically validated; use --validate to enforce it.

> Release review: 6 breaking finding(s) require review before reuse.

## Summary
- nodes: 1110 → 1109 (-1)
- added: 0   removed: 1   modified: 5
- breaking: 6
- release verdict: breaking changes require review
- total impact: 494 nodes

## Breaking changes
- **ManufacturerUri [i=6007]: Variable removed**
  - BP-Declaration-Removed-Optional: An optional InstanceDeclaration was removed (§3.2.16): a consumer that browsed the optional declaration now finds nothing, even though it was optional. Publish a new namespace instead (§11.3).
  - affects: 494 nodes
- **EnumValues [i=190]: ArrayDimensions: 4 → 5**
  - BP-ArrayDimensions-Immutable: ArrayDimensions shall not change (§3.2.12): consumers sized for the old array cannot read the new one.
  - affects: 453 nodes
- **Location [i=6029]: Modelling rule: Optional → Mandatory**
  - BP-ModellingRule-Tightening: A declaration that was Optional became Mandatory (§3.2.1): consumers must now expect the component to exist.
  - affects: 466 nodes
- **MachineryItemIdentificationType [i=1004]: - HasProperty -> ManufacturerUri (nsu=http://opcfoundation.org/UA/Machinery/;i=6007) : HasProperty**
  - BP-Reference-OptionalChild-Removed: An Optional component was detached (§3.2.16): detaching an InstanceDeclaration is a breaking change even where it was optional, because consumers that browsed it now find nothing.
  - affects: 493 nodes
- **ProcessIrregularity [i=62]: + NotApplicable = 4**
  - BP-EnumValue-Added: An enum value was added (§3.2.4): the value range of the type changes, generated code is incomplete, and a consumer that rejects unknown values refuses the new ones. Use a new namespace (§11.3).
  - affects: 453 nodes
- **ProductInstanceUri [i=6015]: DataType: String (i=12) → Double (i=11)**
  - BP-DataType-Immutable: The DataType of a published Variable or InstanceDeclaration shall not change (§3.2.12): readers decode the value with the old type.
  - affects: 466 nodes

## Removed nodes
- **ManufacturerUri [Variable, ns=Machinery, i=6007]**
  - impact: <Component>
  - impact: <MonitoredElement>
  - impact: <OrderedObject>
  - impact: <Part>
  - impact: <PartSet>
  - impact: <SoftwareItem>
  - impact: Aborted
  - impact: AbortedToInitializing
  - impact: ActiveProgram
  - impact: AlertType
  - impact: AssetId
  - impact: Channel1
  - impact: ChannelMode
  - impact: ChannelState
  - impact: ComponentName
  - impact: Components
  - impact: ContainsMixedParts
  - impact: ControlIdentifier1
  - impact: ControlIdentifierInterpretation
  - impact: CreateDirectory
  - impact: CreateFile
  - impact: CurrentState
  - impact: CustomerOrderIdentifier
  - impact: DefaultInstanceBrowseName
  - impact: Delete
  - impact: DeviceClass
  - impact: EURange
  - impact: EndUserObligated
  - impact: Ended
  - impact: EndedToInitializing
  - impact: EngineeringUnits
  - impact: EnumValues
  - impact: Equipment
  - impact: EquipmentID
  - impact: ErrorCode
  - impact: FeedOverride
  - impact: FileSystem
  - impact: HardwareRevision
  - impact: IMachineTagNameplateType
  - impact: IMachineVendorNameplateType
  - impact: IMachineryItemVendorNameplateType
  - impact: Id
  - impact: Identification
  - impact: Identifier
  - impact: InitialOperationDate
  - impact: Initializing
  - impact: InitializingToAborted
  - impact: InitializingToRunning
  - impact: InputArguments
  - impact: Interrupted
  - ... and 124 more

## Modified nodes
- **EnumValues [Variable, ns=MachineTool, i=190]**
  - Attributes: 4 → 5
  - ArrayDimensions: 4 → 5
  - Instance value changed (use --show-values for old/new XML)
  - impact: 158 nodes
- **Location [Variable, ns=Machinery, i=6029]**
  - Modelling rule: Optional → Mandatory
  - impact: 165 nodes
- **MachineryItemIdentificationType [ObjectType, ns=Machinery, i=1004]**
  - - HasProperty -> ManufacturerUri (nsu=http://opcfoundation.org/UA/Machinery/;i=6007) : HasProperty
  - impact: 173 nodes
- **ProcessIrregularity [DataType, ns=MachineTool, i=62]**
  - + NotApplicable = 4
  - impact: 158 nodes
- **ProductInstanceUri [Variable, ns=Machinery, i=6015]**
  - DataType: String (i=12) → Double (i=11)
  - impact: 165 nodes

## Namespace changes
- **Machinery (http://opcfoundation.org/UA/Machinery/)**
  - nodes: 134 → 133 (-1)
  - references: 518 → 515 (-3)
  - datatypes: 0 → 0

## Impact
- total impact: 494 nodes
- impact namespaces: MachineTool 381, Machinery 35, ShowCaseMachineTool 78
