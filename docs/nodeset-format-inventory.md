# OPC UA NodeSet-Formatinventar — Phase 2

**Umfang:** statische `UANodeSet`-Dokumente gegen die im Scope gepinnte Schema-Datei (Model Version 1.05.04) und die Parser-/Exporter-Verarbeitung. Das XSD enthält zusätzlich `UANodeSetChanges` und `UANodeSetChangesStatus`; diese Änderungssätze gehören nicht zum derzeit festgelegten statischen Nodeset-Profil und werden nicht als Nodeset-Dokumente akzeptiert.

**Status:** Arbeitsinventar; kein Vollständigkeits- oder Konformitätsnachweis. `XSD` = Schema geprüft; `parse` = Eingangsdaten werden in den Domainbestand übernommen; `emit` = Exportverhalten; `tests` = vorhandene oder in Phase 2 ergänzte Regressionstests.

## Root und Dokumenttabellen

| XSD-Element / Feld | Parse / Domain | Export | Status / offene Arbeit |
| --- | --- | --- | --- |
| `UANodeSet` | Root-Name wird geprüft; Namespace, Tabellen, Root-Extensions und Node-Klassen werden gelesen; `LastModified` wird nicht übernommen. | Deterministischer Root in der Nodeset-XML-Namespace; Root-Extensions werden im Merged-Export geschrieben; `LastModified` wird absichtlich nicht geschrieben. | Unterstützt; gesamtes Dokument muss zusätzlich gegen die gepinnte Schema-Datei geprüft werden. |
| `NamespaceUris` | URI-Reihenfolge wird in Dokumentindizes aufgelöst; `UriIndex` bleibt Legacy-Eingabe; absolute URIs mit `http:` oder `urn:` werden akzeptiert. | Nur verwendete URIs, deterministisch neu indiziert; UA Namespace bleibt Index 0. | Unterstützt; Index-, Alias- und Reindex-Invarianten durch Tests absichern. |
| `ServerUris` | 1-basierte Serverindizes werden auf Server-URIs aufgelöst. | Verwendete Server werden deterministisch neu indiziert. | Unterstützt; zusätzliche Round-trip-Fälle mit mehreren Server-URIs ergänzen. |
| `Models` / `Model` | `ModelUri` akzeptiert absolute HTTP(S)- und URN-URIs; `XmlSchemaUri`, `Version`, `PublicationDate`, `ModelVersion`, `AccessRestrictions`, `RolePermissions` und `RequiredModel`-Einträge werden in `ModelInfo` übernommen. | Erhaltene Model-Metadaten werden ausgegeben; Modell-RolePermissions werden aus aufgelösten RoleIds neu indiziert. | ModelTable RolePermissions / AccessRestrictions und URN-ModelUri in Phase 2 ergänzt; mehrfache ModelTable-Deklarationen melden diese Felder als Konflikt. Normative Presence-/Version-Regeln und feldgenaue Release-Diffs bleiben offen. |
| `RequiredModel` | Direkte Abhängigkeiten samt Versionsangaben werden gespeichert. Verschachtelte RequiredModels oder RolePermissions werden abgelehnt; AccessRestrictions werden erhalten und der Export blockiert deren unzulässigen Verlust. | Eintrag wird nur geschrieben, wenn er im Output-Namespace-Set liegt; verbotene Metadaten werden nicht still entfernt. | Strukturtests ergänzen; Zyklen und normative Dependency-Regeln gehören in Phase 3. |
| `Aliases` | Aliases werden vor Node-Parsing aufgelöst. | Erforderliche Standard-ReferenceType-Aliases werden deterministisch erzeugt. | Semantische Bedeutung bleibt erhalten; Quell-Aliasnamen sind kein round-trip-Vertrag. |
| Root-`Extensions` | Jedes `Extension` wird als opakes XML-Fragment in `DocumentInfo` bewahrt; DOM- und Streaming-Pfad müssen gleich bleiben. | Merged Export schreibt die Fragmente in die Root-`Extensions`. Split Export verweigert diese Eingabe explizit, da die globale Extension nicht ohne Fachregeln auf mehrere Namespace-Dateien verteilt werden kann. | In Phase 2 abgesichert; keine stille Pruning- oder Duplizierungsentscheidung. |
| `LastModified` | Wird derzeit nicht in `DocumentInfo` übernommen. | Wird für deterministische Exporte nicht geschrieben. | Bewusste Normalisierung noch als öffentliche Formatentscheidung/Diagnose dokumentieren; keine Konformitätsbehauptung aus unverändertem Round-trip ableiten. |
| `UANodeSetChanges`, `UANodeSetChangesStatus` | Werden nicht als statische `UANodeSet`-Dokumente akzeptiert. | Werden nicht erzeugt. | Explizit außerhalb des statischen Nodeset-Scopes; bei Bedarf separates Profil/Parserprojekt. |

## Node-Klassen der statischen `UANodeSet`-Auswahl

Das gepinnte XSD definiert diese Root-Node-Elemente. Parser und Exporter werden für alle Zeilen mit positiven und negativen XSD-/Round-trip-Tests abgedeckt.

| Node-Klasse / Element | Parse / Domain | Export | Zu prüfende Bereiche |
| --- | --- | --- | --- |
| `UAObject` | `NodeClass.OBJECT`; gemeinsame Attribute, References, RolePermissions, Extensions. | Objekt-Attribute gemäß Klassen-Allowlist. | EventNotifier, DesignToolOnly, ParentNodeId, Modellierungsregeln. |
| `UAVariable` | `UAVariable`; DataType, ValueRank, ArrayDimensions, Value, Translation. | DataType/Value neu indiziert; Translation nach XSD-Reihenfolge. | Value gegen Typ, AccessLevel-Felder, Namespace-/Server-IDs innerhalb Value. |
| `UAMethod` | `UAMethod`; MethodDeclarationId und `ArgumentDescription`-Fragmente. | ArgumentDescription-Text wird jetzt erhalten und an schema-valider Position geschrieben. | Argument-Reihenfolge, lokalisierte Beschreibungen und Round-trip. |
| `UAView` | `UAView`; View-Attribute und References. | ContainsNoLoops/EventNotifier. | XSD-Booleanwerte und optionale Defaults. |
| `UAObjectType` | `UAObjectType`; IsAbstract und References. | IsAbstract und Klassenattribute. | Reference-/Subtype-Constraints sind zusätzliche semantische Prüfung. |
| `UAVariableType` | `UAVariableType`; DataType, ValueRank, ArrayDimensions, Value. | Klassenattribute und Value. | Value-/DataType-Konsistenz und Defaults. |
| `UADataType` | `UADataType`; Purpose und Definition mit Fields. | Definition und Field-Metadaten. | Structure/Enum/Union/OptionSet, Translation-/Default-Verhalten. |
| `UAReferenceType` | `UAReferenceType`; Symmetric und InverseName. | Klassenattribute und lokalisierte InverseName. | Supertyp-/Symmetry-Semantik getrennt gegen Part 3 prüfen. |
| `UAInterface` | Parser akzeptiert die ältere `UAInterface`-Schreibweise. | Kein XSD-Element; wird als `UAObjectType` serialisiert. | Legacy-Kompatibilität ausweisen; nicht als gültige Eingabe des gepinnten XSD-Profils bewerten. |

## Gemeinsame Node-Felder und Listen

| Konstruktion | Parse / Exportbehandlung | Status / offene Arbeit |
| --- | --- | --- |
| `DisplayName`, `Description`, `Category`, `Documentation` | Mehrsprachige Display-/Description-Texte und Textlisten werden bewahrt. | Locale-Default und Reihenfolge bei Round-trip-Tests abdecken. |
| `References/Reference` | Ziel, Richtung, Referenztyp-ID und Name werden in `Reference` gespeichert; Modellierungsregel-Referenzen werden als Feld interpretiert. | Alias- und NodeId-Formen, Mehrfachreferenzen und beide Richtungen gegen XSD testen. |
| `RolePermissions/RolePermission` auf Nodes und Models | RoleId wird auf URI-Identität aufgelöst; Permissions werden als unsigned integer gespeichert. | Export reindiziert IDs; RoleId ist Dependency für Closure/Validator/Namespace-Auswertung; ModelTable-Einträge werden in merged und split Dateien erhalten. | Round-trip, fehlende Ziele, externe Roles und ungültige RequiredModel-Metadaten gegen Strict-Profil prüfen. |
| `Extensions/Extension` auf Nodes | Opaque XML-Fragmente bleiben erhalten. | Round-trip, unbekannte Namespace-Prefixes und Exportverlustfälle prüfen. |
| `Value` | Originalfragment bleibt für Ausgabe erhalten; separate Vergleichsrepräsentation löst NodeIds und QualifiedNames auf. | Alle Variant-Typen und problematische Identifier-/Namespaceformen aus Part 6 testen. |
| `Translation` | Einzelne Translation-Fragmente werden eingelesen. | XSD erlaubt sie nur bei `UAVariable`; ungültige Klassen müssen diagnostiziert oder sicher blockiert werden. |
| `ArgumentDescription` | Method-lokale Name-/Description-Fragmente werden eingelesen. | Kein NodeId-Reindex nötig; Reihenfolge und Locale erhalten. |

## Attribute-Inventar

| XSD-Gruppe | Attribute | Parse-/Emitstatus |
| --- | --- | --- |
| `UANode` | `NodeId`, `BrowseName`, `WriteMask`, `UserWriteMask`, `AccessRestrictions`, `HasNoPermissions`, `SymbolicName`, `ReleaseStatus` | Identitäten werden semantisch aufgelöst; verbleibende Attribute werden als Strings gelesen und über Klassen-Allowlisten ausgegeben. |
| `UAInstance` | `ParentNodeId`, `DesignToolOnly` | ParentNodeId wird aufgelöst; DesignToolOnly wird als erlaubtes Klassenattribut ausgegeben. |
| `UAObject` | `EventNotifier` | Passthrough-Allowlist. |
| `UAVariable` | `DataType`, `ValueRank`, `ArrayDimensions`, `AccessLevel`, `UserAccessLevel`, `MinimumSamplingInterval`, `Historizing` | DataType/Rank/Dimensions erhalten eigene Domainfelder; übrige Attribute bleiben in der Attribut-Map. |
| `UAMethod` | `Executable`, `UserExecutable`, `MethodDeclarationId` | MethodDeclarationId wird aufgelöst; boolesche Attribute werden gemäß Allowlist serialisiert. |
| `UAView` | `ContainsNoLoops`, `EventNotifier` | Passthrough-Allowlist. |
| `UAType` | `IsAbstract` | XML-Schema-Booleanwerte `true`/`false`/`1`/`0` werden gelesen; ungültige Lexeme werden abgelehnt. |
| `UAVariableType` | `DataType`, `ValueRank`, `ArrayDimensions` | Eigene Domainfelder, Reindex beim Export. |
| `UADataType` | `Purpose` | Passthrough-Allowlist; Purpose-Enumwerte erhalten. |
| `DataTypeDefinition` | `Name` wird als `QualifiedName` mit URI und Source-Index-Hinweis gespeichert; `SymbolicName`, `IsUnion`, `IsOptionSet`, `BaseType` | Parser löst `Name` auf die URI auf; Export weist den Zielindex unabhängig vom NodeId-Index neu zu. Struktur-, Union-, Enum- und OptionSet-Definitionen werden unterstützt. | Round-trip für fremdnamespace-qualified Definition.Name und obsolete BaseType-Kompatibilität weiter testen. |
| `DataTypeField` | `Name`, `SymbolicName`, `DataType`, `ValueRank`, `ArrayDimensions`, `MaxStringLength`, `Value`, `IsOptional`, `AllowSubTypes` | In `FieldMetadata`/Membertypen abgebildet; schema-defaults und Member-Reihenfolge testen. |
| `UAReferenceType` | `Symmetric`, lokalisierte `InverseName` | Symmetric als Klassenattribut; InverseName localized. |
| `ModelTableEntry` | `ModelUri`, `XmlSchemaUri`, `Version`, `PublicationDate`, `ModelVersion`, `AccessRestrictions`; `RolePermissions` | Model-Headerfelder werden jetzt geparst und ausgegeben; RequiredModel-Felder, Defaultwerte und unzulässige Kombinationen noch umfassender testen. |

## Phase-2-Nichtziele und Folgephasen

- Die Matrix oben ist ein Code-/XSD-Inventar, nicht die vollständige normative Klauselmatrix.
- `UANodeSetChanges`-Transaktionen werden in dieser Version nicht unterstützt.
- Semantische Normregeln (Pflichtfelder, Kardinalitäten, Typkonsistenz, Dependency-Zyklen) werden in Phase 3 formalisiert und als Validator-Regeln implementiert.
- Profil-/Best-Practice-Checks, insbesondere OPC 11030, bleiben getrennt von normativen XSD-/Core-Spec-Ergebnissen.
