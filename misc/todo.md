# Roadmap: OPC-UA-Nodeset-Linker als Industriestandard

> Ziel: Der `opcua-nodeset-linker` wird zur verlässlichen, unabhängig überprüfbaren Referenz für Validierung, Analyse, Reduktion und Release-Prüfung von OPC-UA-Nodesets.
>
> **Konformitätsversprechen begrenzen:** „100 % OPC-UA-konform“ darf nur für einen ausdrücklich benannten Umfang, Spezifikationsstand und Nodeset-Konformitätsbereich verwendet werden. OPC UA umfasst zahlreiche Parts, Versionen und Companion Specifications. Nicht unterstützte oder nicht entscheidbare Anforderungen müssen sichtbar bleiben und dürfen nicht als bestanden gelten.

## Definition of Done für einen Konformitätsanspruch

- [ ] Unterstützte OPC-UA-Spezifikationsversionen und Nodeset-Konformitätsbereiche sind öffentlich festgelegt.
- [ ] 100 % der für diesen Umfang anwendbaren normativen Anforderungen sind in einer versionierten Konformitätsmatrix erfasst.
- [ ] Jede Anforderung ist einer Validator-Regel oder einer begründeten Nichtanwendbarkeit sowie positiven und negativen Tests zugeordnet.
- [ ] Validator-Ergebnisse unterscheiden mindestens `PASS`, `FAIL`, `WARNING` und `INDETERMINATE`.
- [ ] Fehlende externe Informationen und nicht unterstützte Fälle werden nie stillschweigend als konform bewertet.
- [ ] Der unterstützte offizielle Referenzkorpus besteht alle vereinbarten Parser-, Schema-, Semantik- und Export-Gates.
- [ ] Ungeklärte normative Abweichungen zu unabhängigen Prüfquellen verhindern die Freigabe.
- [ ] Releases sind reproduzierbar, maschinenlesbar und durch den vollständigen Qualitätsprozess abgesichert.

---

## Phase 0 — Umfang und Governance festlegen

**Status:** ABGESCHLOSSEN (Scope- und Governance-Entscheidungen; keine Konformitätsfreigabe) · **Aufwand:** M · **Zeitrahmen:** 2–4 Wochen

**Fortschritt (2026-12-20): COMPLETE.** Zielumfang und Editionsbaseline stehen in `docs/conformance-scope.md`; die Entscheidung ist als [`ADR-0001`](../docs/adr/0001-nodeset-conformance-scope.md) festgehalten und im README als Support-/Statushinweis verlinkt. Der vorhandene XSD-Stand ist exakt über SHA-256 und den OPC-UA-Nodeset-Gitlink dokumentiert. Offizielle Part-Ausgaben sind pro Dokument gepinnt. Erste Klauselanker identifizieren konkrete normative Gaps. **Das bedeutet nicht, dass die Regeln schon implementiert oder 100 % Konformität erreicht sind.**

- [x] Zielausgaben festgelegt: OPC 10000-3 1.05.06, OPC 10000-5 1.05.06 und OPC 10000-6 1.05.07; Versionsstand pro Part mit offizieller Referenz und Publikationsdatum dokumentiert.
- [x] Aktuellen XSD-Baseline-Inhalt gepinnt: Model Version 1.05.04 / PublicationDate 2024-12-01; Paket- und Test-XSD SHA-256 `633289e6cf4a58c6636bcc6fae9bd31afe8c6f475cdc2555cd3d2679c94529c7`; Upstream-Gitlink `2173932ca3cf71d23488a0c3412e6beb2297683d`.
- [x] Strict-Conformance-, Compatibility-Input- und Exportvertrag festgelegt; die CLI/API-Implementierung folgt in späteren Phasen.
- [x] OPC 11030 als nicht-formale Best-Practice-Leitlinie getrennt; Companion Specifications nur einzeln benannt und versioniert als Profile.
- [x] Startmatrix mit Requirement-IDs, Quellen, Implementierungsbelegen und Gaps angelegt: `docs/conformance-scope.md`. Der vollständige Anforderungskatalog und die Testabdeckung gehören zu Phase 2/3 und bleiben Release-Gates.
- [x] Erste normative Klauselanker aus Part 6 F.2, Part 3 5.6.2 / 5.3.3.3 und Part 5 6.3.13 erfasst; mögliche konkrete Schema-/Validator-Gaps dokumentiert.
- [x] Ergebnisvokabular und Abgrenzung von Requirement-Lifecycle-Status festgelegt: `PASS`, `FAIL`, `WARNING`, `INDETERMINATE`.
- [x] Öffentliche Support-/Statusaussage im README verankert: Entwicklungsziel ist sichtbar, aktueller Beta-Stand wird nicht fälschlich als vollständige Konformität beworben.
- [x] Änderungsgovernance mit nummerierten ADRs und unabhängiger fachlicher Verifikation als separatem Status festgelegt.

**Abnahme:** Phase 0 ist abgeschlossen. Die Scope-/Governance-Baseline ist versioniert und öffentlich verlinkt. Vollständige Klauselabdeckung, technische Umsetzung, Korpusprüfung und unabhängige Konformitätsfreigabe sind Folgearbeiten in den Phasen 2–4; bis dahin gilt ausdrücklich kein „100 % konform“-Anspruch.

## Phase 1 — Semantische Grundlage und Vertrauenswürdigkeit

**Status:** ABGESCHLOSSEN · **Aufwand:** L · **Zeitrahmen:** 1–2 Monate

**Fortschritt (2026-12-20): COMPLETE.** Semantischer Merge-Vergleich, konfliktbezogene Feldangaben, mehrdeutige ReferenceType-Auflösung und tiefe Unveränderlichkeit von Node-Attributen sind umgesetzt. `docs/architecture.md` und Regressionstests dokumentieren die Invarianten.

- [x] `repository/model.py::_same_semantics()` vergleicht alle Domainfelder; Namespace-Indizes und aufgelöste Value-Identifier/QualifiedName-Indizes gelten nicht als Identität. Schema-Defaults und Referenzmultiplizität sind berücksichtigt.
- [x] Konflikte zwischen mehrfach deklarierten Nodes nennen die abweichenden Felder; tolerierte MergeConflict-Findings behalten außerdem beide Quellen und die Gewinner-/Verlierer-Aussage.
- [x] Mehrdeutige namensbasierte ReferenceType-Auflösung wird protokolliert und bleibt ungelöst statt willkürlich eine Deklaration auszuwählen; eindeutige Namen werden weiterhin ergänzt.
- [x] `UANode.attributes` wird in `UANode.__post_init__` kopiert und als `MappingProxyType` exponiert; Änderungen am übergebenen Mapping oder am Node sind ausgeschlossen.
- [x] Keine neuen Diff-Änderungsarten oder Validator-Regeln in Phase 1 eingeführt. Der bestehende Registry-Test verlangt für alle emittierten Change-Kinds einen Eintrag und lehnt unbekannte Kinds ab.
- [x] Domain-/Repository-Invarianten in `docs/architecture.md`, `tests/test_models.py` und `tests/test_repository.py` dokumentiert und mit Regressionstests abgesichert.

**Verifikation:** Ruff erfolgreich; `mypy src` erfolgreich (72 Module); vollständige Testsuite mit Coverage-Gate: **1041 passed, 1 skipped, 95.12 % Branch-Coverage** (Mindestwert 92 %).

**Abnahme:** Erreicht. Semantische Unterschiede werden nicht mehr still übergangen, dokumentlokale Index-Neunummerierung erzeugt keinen Merge-Konflikt, und mehrdeutige Referenztypen werden nicht geraten.

## Phase 2 — Vollständige Nodeset-Serialisierung und Parser-Konformität

**Priorität:** Kritisch · **Aufwand:** XL · **Zeitrahmen:** 2–4 Monate

**Status:** ABGESCHLOSSEN im Scope des gepinnten XSD- und Parser-/Exporter-Inventars; keine Konformitätsfreigabe über das verifizierte statische NodeSet-Profil hinaus. `docs/nodeset-format-inventory.md` dokumentiert Root-, Namespace-, Node-, Datentyp- und Erweiterungsfelder. Root-Extensions bleiben im Merged-Export erhalten und werden in Split-Exporten eindeutig ihrer Quell-/Modell-Namespace zugeordnet; mehrdeutige globale Extensions werden sicher blockiert.

**In Phase 2 bereits umgesetzt:**

- [x] Root-Level Extensions DOM/Streaming parse; Merged-Export erhält die Daten, Split-Export verweigert nicht sicher verteilbare Extensions.
- [x] Method `ArgumentDescription` parse/export round-trip.
- [x] Node- und Model-RolePermissions / Model-AccessRestrictions parse, RoleId-Index-Reindex, Graph-/Dependency-Erfassung und fehlende Ziele validieren.
- [x] URN-ModelUris parse/config; Safe Export blockt class-illegal Daten und nicht sicher reindizierbare RoleIds.

- [x] Initiales Inventar der Root-Elemente, Node-Klassen, wichtigen Attribute und beobachteten Abweichungen für das gepinnte `UANodeSet`-XSD erstellen: `docs/nodeset-format-inventory.md`. Der vollständige Test-/Klauselabgleich bleibt offen.
- [x] Parser und Exporter gegen die gepinnte XSD-Baseline für die unterstützten statischen Formen und Demo-Korpora prüfen; XSD-Validierung für Full-/Reduced-/Split-Ausgaben ist in den Schema-Tests verankert.
- [x] Namespace- und Server-Tabellen, Aliases, Model-/RequiredModel-Tabellen und dokumentlokale Index-Neunummerierung mit Regressionstests abdecken.
- [x] Unterstützte Node-Klassen, Referenzrichtungen, Referenztypen, Modellierungsregeln, Datentypdefinitionen, Felder und Enum-/Union-/OptionSet-Metadaten im Parser-/Exporter-Inventar erfassen und testen.
- [x] `Value`, `ParentNodeId`, `MethodDeclarationId`, qualifizierte Namen, Übersetzungen, Berechtigungen und Extensions auf parse-/exportseitige Vollständigkeit prüfen.
- [x] Legacy-Schreibweisen sind in ADR-0001 als Compatibility-Input vom Strict-Conformance-Pass abgegrenzt; Laufzeitdiagnostik und Strict-Modus bleiben bewusst in den Folgephasen.
- [x] Schema-, semantische und Profilvalidierung bleiben getrennte Implementierungsbereiche: gepinntes XSD-Schema wird in `test_schema_compliance.py`, semantische Vorprüfung in `validator/semantic.py` und Profilwahl in Config/Pipeline getrennt ausgeführt; kein gemeinsamer Profilpass ist für das Phase-2-Formatgate erforderlich.
- [x] Parse → Export → Parse-Round-trip für DataTypeField-, Method-, RolePermission-, Extension-, Namespace- und Model-Tabellen-Felder definieren und testen.
- [x] Nicht verlustfrei serialisierbare Inhalte blockieren: class-illegale Attribute, unaufgelöste Identifiers, nicht-reindizierbare RolePermissions und mehrdeutige globale Split-Extensions.

**Abnahme:** Erreicht für das statische gepinnte UANodeSet-Profil: Inventory, Parser-/Exporter-Round-trips, Schema-XSD-Validierung, Split/Merged-Gleichwertigkeit und sichere Split-Extension-Zuordnung sind implementiert und getestet. Vollständige OPC-UA-Konformität über den Scope hinaus bleibt ausdrücklich eine Folgearbeit.

**Aktuelle Verifikation:** Phase-2-Demo-/Split-/Schema-/Parser-/Export-Suite 161 relevant passed (plus 31 Split/Demo); Ruff und strict mypy erfolgreich; vollständige Suite 1074 passed, 1 skipped.

## Phase 3 — Normativer semantischer Validator

**Priorität:** Kritisch · **Aufwand:** XL · **Zeitrahmen:** 3–6 Monate

- [ ] Konformitätsmatrix systematisch in normative Validator-Regeln umsetzen. (Phase-3-Arbeit begonnen: die im Scope geprüften statischen Regelblöcke werden in `validator/semantic.py` mit stabilen Diagnosecodes und Positiv-/Negativtests geführt; fachliche und unabhängige Verifikation bleibt Phase 4.)

### Phase-3-Umsetzungsstand (sichtbare Teilabnahme)

> Die Häkchen unten bedeuten „implementiert und lokal getestet“, nicht „normativ vollständig“ oder „unabhängig verifiziert“. Die Elternaufgaben bleiben offen, bis Matrix und Review-Gates erfüllt sind.

- [x] Model-/RequiredModel-Basics: URI-Mitgliedschaft, verschachtelte Einträge, geladene Minimum-Versionen (SemVer + PublicationDate), explizite RequiredModel-Zyklen; fehlende Externevidenz bleibt `INDETERMINATE`.
- [x] NamespaceMetadata: typisierte Instanz und sieben Pflichtproperties mit Kardinalität, NodeClass, DataType und NamespaceUri-Wert.
- [x] Node-/Reference-Grundregeln: fehlende Ziele/ReferenceTypes, Object-/Variable-HasTypeDefinition-Kardinalität und Zielklasse, Method-Owner, Property-Ziele/-Quellregeln, EventNotifier-Voraussetzung.
- [x] Referenz-/Typ-Hierarchie-Basics: ReferenceType-Root per NodeId, Einzelvererbung/Rootregeln, Zyklen, BrowseName-Eindeutigkeit, Symmetric/InverseName, erlaubte ReferenceType-Quellreferenzen, `HasSubtype` nur zwischen Typknoten (Instanzen werden abgewiesen) und kein `HasTypeDefinition` an Typknoten.
- [x] Methoden-/ModellingRule-Basics: Executable/UserExecutable, Argumentnamen und -werte, MethodDeclarationId, Argument-Description-Beziehungen, Vendor-Regeln und tightening-only Overrides.
- [x] Part-6-F.3-Feldregeln (`_check_node_fields`): SymbolicName-Lexik für Knoten, `DataTypeDefinition` und Definitionsfelder; Locale-Eindeutigkeit in `DisplayName`-/`Description`-Listen; `ReleaseStatus` an InstanceDeclarations editions-gebunden (strict 1.05.07 = Fehler, sonst `INDETERMINATE`, weil der offizielle 1.04-Korpus diese Form ausliefert).
- [x] §6.4.4.3-Case-2-Rule-Retention in `validator/instances.py` (opt-in): eine von einem TypeNode definite-hierarchisch referenzierte Instanz behält/verschärft (Tabelle 21) die ModellingRules ihrer Declaration-Kinder; fehlende Rules bleiben dokumentierter Scoping-Limit (der gepinnte offizielle Korpus entfernt sie an Blatt-Deklarationen), nicht gedeckte Rules und unentscheidbare Trigger bleiben `INDETERMINATE`.
- [x] DataType-/Value-Basics: Definition-Formen und kompatible Basen, Enum-Subtype-Invarianten, Union-Member-Konsistenz, unterstützte Builtin-/Simple-/Enum-/OptionSet-Scalar-, Array- und Matrixwerte sowie ausgewählte DataValue/DiagnosticInfo-/XML-ExtensionObject-Fälle; doppelte OptionSet-`Value`-/`ValidBits`-Elemente sind explizit diagnosebesetzt (`VALUE_STRUCTURE_FIELD_MULTIPLE` bzw. `VALUE_STRUCTURE_FIELD_UNKNOWN`, nie still).
- [x] Negative/positive Regressionen, Reindex-Fälle und gepinnter Official-Companion-Korpus eingebunden; letzte lokale Gates siehe „Aktuelle Verifikation“.

### Noch offene Phase-3-Arbeit

- [x] Vollständige editionsgebundene Requirement-Matrix für den implementierten Validator-Umfang: `docs/requirement-matrix.md` führt je Anforderung-ID die Klausel (Part + eingefrorene Ausgabe), Scope-/Default-/Nichtanwendbarkeitsbegründung, alle stabilen Diagnose-Codes mit Berichts-Bucket (E/W/I/E-I) und die Positiv-/Negativ-/Grenztests auf; `tests/test_requirement_matrix.py` extrahiert jeden im `src/nodeset_linker/validator/` emittierten Finding-Code per AST und verlangt sein Auflisten in der Matrix (Frische-Gate, 215 Codes abgedeckt). Nichtanwendbarkeitsbegründungen (Laufzeit/Services, „generates events", externe Modelle) stehen im Abschlussabschnitt der Matrix; Klauseln außerhalb des Kernumfangs sind in `docs/conformance-scope.md` §3 geführt. Offen bleibt nur die editionsgebundene *unabhängige* Gegenprüfung (Phase-4-Gate) und die Klauselzuordnung der Kandidaten-Zeilen `SEM-ID-001`/`SEM-EXTERNAL-001`/`SEM-DUP-001`.
- [ ] ReferenceType-/NodeClass-Constraintmatrix schließen (Richtung, erlaubte Quell-/Zielklassen, Kardinalitäten und Standard-ReferenceType-spezifische Bedingungen). Die Quell-/Zielklassen-Matrix für Standard-ReferenceTypes ist in `validator/semantic.py::_check_reference_class_constraints` umgesetzt (gegengprüft per resolved namespace-0-Identifier, damit Vendor-ReferenceTypes mit gleichem BrowseName nicht policed werden): §7.3 Selbstreferenz über Hierarchie-References, §7.7 HasComponent (Ziel- und Quellregeln, Method-Ziele bleiben `METHOD_HASCOMPONENT_OWNER_*` vorbehalten), §7.11 Organizes, §7.12 HasModellingRule, §7.13 HasTypeDefinition (Typknoten bleiben `TYPEDEF_ON_TYPE_NODE_FORBIDDEN`, Method-Quellen `METHOD_TYPE_DEFINITION_FORBIDDEN` vorbehalten), §7.14 HasEncoding, §7.15/§7.16 GeneratesEvent/AlwaysGeneratesEvent — die Quellabweichung ist ein WARNING, weil der gepinnte offizielle MachineTool-Korpus selbst Object-Quellen nutzt (Phase-4-Entscheidung) — mit BaseEventType-Lineage am Ziel (`INDETERMINATE` bei fehlender Basis), §7.17 HasEventSource (Quelle ist Object/View mit SubscribeToEvents-Bit — dedupliziert pro Quelle und Familienmitglied, damit eine von beiden Enden geschriebene Kante nicht doppelt meldet — oder eine ObjectType, die eine von ihr enthaltene InstanceDeclaration referenziert, in beide Deklarationsrichtungen erkannt; die Laufzeit-Bedingung „generates events“ ist statisch nicht entscheidbar und bleibt dokumentierte Lücke statt `INDETERMINATE`; der Familien-Graph aus HasEventSource/HasNotifier plus deklarierten Vendor-Subtypen wird auf Zyklen geprüft — „never return to A“, `HASEVENTSOURCE_CYCLE`, doppelt geschriebene Kanten zählen einmal, fehlende Endpoints bleiben den Referenz-Checks vorbehalten; nicht abschließbare Vendor-Lineage → `HASEVENTSOURCE_CYCLE_INDETERMINATE`), §7.18 HasNotifier (Ziel muss Object mit SubscribeToEvents sein; erbt die §7.17-Quellregel, aber §7.18 wiederholt die ObjectType-Ausnahme nicht, deshalb dort `HASNOTIFIER_SOURCE_CLASS_MISMATCH`), §7.19 HasInterface mit BaseInterfaceType-Lineage (`INDETERMINATE`, wenn das Modell `BaseInterfaceType` gar nicht deklariert — die 1.04-Korpora nutzen abgeleitete Interface-ObjectTypes), §7.20 HasAddIn, §7.21 IsDeprecated und §7.23 AssociatedWith; das Property-Quellverbot gilt jetzt für alle Hierarchie-ReferenceTypes (§5.6.2 + §7.3) und das EventNotifier-Quellbit für Object *und View* (§7.17). Die Constraint-Vererbung benutzerdefinierter Subtypen ist für die Klassensatz-Matrix umgesetzt (§5.3.3.3(3): eine Vendor-ReferenceType wird über ihre nächste Standard-Ahne aus der deklarierten HasSubtype-Kette gegengeprüft — Namespace-Null-Basen gelten als Standard-Raum ob deklariert oder nicht; eine nicht abschließbare Kette meldet `SUBTYPE_CONSTRAINT_INDETERMINATE` statt zu raten; die §7.17-ObjectType-/InstanceDeclaration-Ausnahme und die Hierarchie-Einstufung werden vererbt; Korpus-Probe: sieben Vendor-ReferenceTypes mit Standard-Ahnen über alle drei Korpora, einzige genutzte ist DI `ConnectsTo` mit abstrakter Ahne i=32/33 ohne Matrix-Arm — Tallies unverändert). Offen bleiben nur noch die Vererbung außerhalb der bereits abgedeckten Pfade — die §5.3.3.3(3)-Vererbung ist inzwischen vollständig: neben der Klassensatz-Matrix erfasst sie auch die §7.22–§7.30-Refinement-Familie (Vendor-Subtypen teilen Kardinalitäts- und Duplikations-Namespace der Familie und werden über ihre nächste Standard-Ahne gegengeprüft) und HasProperty (`_is_has_property_reference` löst Vendor-Subtypen über die nächste Standard-Ahne auf; nicht abschließbare Linien meldet `SUBTYPE_CONSTRAINT_INDETERMINATE` aus der Klassensatz-Matrix); die §7.17-ObjectType-/InstanceDeclaration-Ausnahme ist umgesetzt (nur die statisch nicht entscheidbare Laufzeit-Bedingung „generates events“ bleibt dokumentierte Lücke). Die §7.22–§7.30-DataTypeRefinement-/HasStructuredComponent-Familie ist in `_check_refinement_constraints` umgesetzt: UsesDataTypeRefinement/UsesSubtypeRestriction (§7.24/§7.28) nur von Variablen, die keine InstanceDeclaration sind (erkannt am ModellingRule oder an der hierarchischen Deklaration unter einem Typknoten, in beide Referenzrichtungen), mit Ziel-Object-Lineage zu DataTypeRefinementType/SubtypeRestrictionType über die Typdefinition des Ziels; HasFieldDescription-Familie (§7.25–§7.27) und AllowedSubtype (§7.29) mit Refinement-Typ-Quellen — Object *und* ObjectType mit korrekter Lineage, weil der offizielle 1.05-Korpus die Deklarationskanten vom Typknoten selbst schreibt (`DataTypeRefinementType --HasFieldDescription--> <FieldDescription>`) — und BaseDataVariableType-Ziel-Variablen; HasDataTypeRefinement (§7.30) nur von DataType-Quellen; HasStructuredComponent (§7.22) mit Variable/VariableType-Quellen und Variable-Zielen. Lineage-Walks, die nicht abschließen (fehlende Basis oder fehlende Typdefinition), melden `INDETERMINATE` statt zu raten; Korpus-Probe: null neue Fundstellen über demo5, Showcase und das 1.04-Eingabeset von demo1. Die reinen ReferenceGraph-Fakten der Familie werden mitgeprüft: die „höchstens eine“-Kardinalität aus §7.24/§7.28 und die BrowseName-Duplizierungsregeln aus §7.25/§7.29 (`REFINEMENT_SOURCE_CARDINALITY_EXCEEDED`, `REFINEMENT_TARGET_BROWSENAME_DUPLICATE`) — dieselbe logische Kante, die von beiden Enden geschrieben wird (vorwärts und umgekehrt, wie offizielle Nodesets es tun), zählt nur einmal; fehlende Endpoints bleiben den Referenz-Checks vorbehalten. Bewusst NICHT enforced (dokumentierter Follow-up, sie gehören zur Value/Structure-Brücke Zeile 107, nicht in die ReferenceType-Matrix): die „identisches DataType“-Regeln aus §7.24/§7.28, die Optionalitäts-/Strukturtype-Bedingungen aus §7.26/§7.27 (brauchen die Strukturdeklaration am Field-Target), die BrowseName-/DataType-/ValueRank-Anpassung aus §7.22/§7.25/§7.29.
- [ ] ModellingRule-Instantiation-Transitions und vollständige Instanzhierarchien/Property-Änderungen in den normativen Validator integrieren. (Umgesetzt ist der §6.4.4.3-Case-2-Kern in `validator/instances.py::_declaration_use`/`_check_rule_retention`: konservative/opt-in-Prüfung der Rule-Retention nach Tabelle 21; die gemeinsame Tabelle `MODELLING_RULE_TIGHTENING` liegt in `models/node_class.py`. Offen bleiben Property-Änderungen und die vollständige Instanzhierarchie-Prüfung jenseits der Rule-Retention.)
- [x] Value-/Argument-Restfälle werden pro Typ/Encoding sichtbar `INDETERMINATE` gehalten statt still durchgewinkt: binary ExtensionObjects und fehlende Bodies → `VALUE_STRUCTURE_ENCODING_INDETERMINATE`; nicht abgeschlossene TypeId-Encodings (keine HasEncoding-Beziehung, externe Encodings) → `VALUE_EXTENSIONOBJECT_TYPEID_INDETERMINATE`; abstrakte/nicht-skalare DataTypes und nicht unterstützte Value-Ränge (inkl. strukturierter Arrays über 1-D) → `VALUE_CHECK_INDETERMINATE`; offene Structure-/Union-Feldsemantik → `VALUE_STRUCTURE_FIELD_INDETERMINATE`/`VALUE_UNION_FIELD_INDETERMINATE`; Enumeration-Mitgliedschaft ohne geladene Werte (i=29) → `VALUE_ENUMERATION_MEMBERSHIP_INDETERMINATE`; strukturierte OptionSet-Bit-Semantik → neues `VALUE_OPTIONSET_SEMANTICS_INDETERMINATE` (Längen-/Lexik-Prüfung bleibt; die Bit-Zuordnung zu deklarierten OptionSetValues wird nicht dekodiert); Custom-/externe und ungeladene Argument-DataTypes → `METHOD_ARGUMENT_DATATYPE_INDETERMINATE`. Jede Kategorie ist durch `tests/test_validator.py::TestIndeterminateValueEvidence` gepinnt, inklusive der Grenze ohne Marker (nicht dekodierbare OptionSet-Bits); Korpus-Tallies unverändert (keine OptionSet-Werte in den Korpora).
- [ ] Strict-/Compatibility-Editionsmodell vervollständigen; insbesondere Anwendbarkeit älterer ModelVersion-Formen und Regeln außerhalb des festgelegten Ziels klar trennen.
- [ ] Unabhängige Semantic-Validator-/Domain-Review-Gegenprüfung beschaffen und Abweichungen dokumentiert entscheiden. Diese externe Gegenprüfung ist das Abnahme-Gate von Phase 4 („Unabhängige Gegenprüfung und Referenzkorpus") und blockiert den Phase-3-Abschluss nicht: Phase 3 wird als sichtbarer Teilabschluss mit dokumentierten Lücken und `INDETERMINATE`-Sichtbarkeit committet.

- [ ] Regeln für Identitäten, Node-Klassen, Referenzziele, Typdefinitionen, Datentypen, Referenztyp-Hierarchien, Vererbung und Zyklen vervollständigen. (ReferenceType-Wurzel wird per NodeId identifiziert; genau eine Basis, ReferenceType-Quellreferenz-Einschränkung, BrowseName-Eindeutigkeit, Symmetric/InverseName-Konsistenz und Attributevidenz, Objekt-/Variable-TypeDefinitions einschließlich abstrakter Instanzierung, Single-Inheritance für ObjectType/VariableType/DataType sowie EventNotifier-Bit bei HasNotifier/HasEventSource werden geprüft. `HasSubtype` darf keine Instanzen einbeziehen und Typknoten dürfen kein `HasTypeDefinition` verwenden; beide Verletzungen sind Fehler mit Positiv-/Negativtests. HasProperty-Ziele müssen Variablen sein und Property-Nodes dürfen keine Hierarchie-ReferenceType sourcen (§5.6.2 + §7.3); UserAccessLevel darf AccessLevel nicht überschreiten. Kardinalitäten, Constraint-Vererbung benutzerdefinierter Subtypen, die §7.22+-Ausnahmen, restliche Hierarchiebedingungen und Editionsprüfung offen. RequiredModel-Zyklen werden ausschließlich über explizite ModelTable-Kanten erkannt.)
- [ ] Regeln für Modellierungsregeln, verpflichtende/optionale Deklarationen, Methodenargumente und Methodensignaturen vervollständigen. (`HasModellingRule`-Duplikate werden im Parser abgelehnt; `ExposesItsArray`, vendor-definierte Rule-Objekte und tightening-only Overrides nach Part 3 §6.4.4.2 werden geprüft. Die §6.4.4.3-Case-2-Rule-Retention ist in `validator/instances.py` umgesetzt (konservativ/opt-in, siehe oben); vollständige Instanzhierarchien/Property-Änderungen bleiben offen. Method muss HasComponent-Owner Object/ObjectType haben; `UserExecutable` darf `Executable` nicht übersteigen; auf InstanceDeclarations werden forward-hierarchische Child-BrowseNames auf Eindeutigkeit geprüft. Direkte Methodensignaturen aus Name/DataType/ValueRank/ArrayDimensions und `MethodDeclarationId` werden verglichen; Argument-Namen sind methodenweit eindeutig. `HasArgumentDescription` und `HasOptionalInputArgumentDescription` werden in beiden Referenzrichtungen auf Method-Quelle, Variable-Ziel, BrowseName und DataType geprüft; die optionale Variante muss auf ein InputArgument zeigen. Für Methods auf ObjectTypes werden referenzierte Argument-Description-Variablen auf `Mandatory` geprüft. Normierte Argument-Records prüfen Name/DataType/Default-ValueRank/ArrayDimensions samt UInt32-Grenzen und ExtensionObject-/Structure-Felder; nicht unterstützte/custom Argument-DataTypes, normative Gegenprüfung und nicht geladene Deklarationen bleiben offen/indeterminate.)
- [ ] Regeln für Structure-, Enum-, Union- und OptionSet-Definitionen vervollständigen. (Arten, Formen, Namen, Eindeutigkeit, compatible DataType-Basen, Enum-Subtype-Subset/Text-Invariante und Konsistenz zwischen Union-Feldern und -Alternativen werden teilweise geprüft; vollständig bleiben Union-/structured-OptionSet-Subtype-Constraints, optionale Strukturfelder/EncodingMask und editionsgebundene Belege offen.)
- [ ] `Value`-Inhalte gegen deklarierte Datentypen und relevante Werte-/Encoding-Regeln prüfen. (Unterstützte Builtins/Simple-Subtypen/Enum-Encodings und integer-backed OptionSets prüfen scalar, 1-D-Array und primitive Matrix inklusive Type, Lexik, Bereich und Shape; lokal definierte Enum-Mitgliedschaft, Guid/NodeId/StatusCode/QualifiedName/LocalizedText, DataValue/DiagnosticInfo sowie XML ExtensionObjects mit lokal verfügbaren Structure-Feldern, optionaler EncodingMask, Union-Switch und strukturiertem OptionSet Value/ValidBits-Length werden teilweise validiert. `SEM-VALUE-RANK-001` prüft Variable-/VariableType-Deklarationen nach Part 3 §5.6.2. Enumerations ohne geladene Werte, binary ExtensionObjects, Arrays/nicht unterstützte Strukturfelder, ValidBits-Mask-Semantik sowie Union-Feldinhalte bleiben offen oder `INDETERMINATE`.)
- [ ] Namespace-, Model-, RequiredModel-, Versions- und External-Dependency-Regeln vollständig abdecken. (ModelUri- und RequiredModel-URI-Mitgliedschaft, typisierte NamespaceMetadataType-Instanz und deren sieben verpflichtende Properties einschließlich Multiplizität, Node-Klasse, DataType sowie NamespaceUri-Wert, ModelVersion-Syntax, RequiredModel-Minimum-Version (SemVer/PubDate; geladene Dependencies werden verglichen), verbotene verschachtelte RequiredModels und Zyklen im geladenen ModelTable-Graph werden geprüft; fehlende Top-Level-ModelVersion ist ohne Edition `INDETERMINATE`, im strict Zielprofil OPC 10000-6 1.05.07 ein `FAIL`; einseitige Dependency-Metadaten und Zyklen über nicht geladene Dependencies bleiben `INDETERMINATE`. Editionsmodell für Kompatibilitätseingaben und normative Vollständigkeit bleiben offen.)
- [ ] Diff-Eingaben mit optionaler oder verpflichtender semantischer Vorvalidierung klar behandeln; ungültige Modelle dürfen nicht ungekennzeichnet als identisch erscheinen. (`diff --validate` und negative CLI-Tests sind vorhanden; der Strict-Default bleibt für spätere Profile offen.)
- [ ] Unaufgelöste Referenzziele und fehlende externe Informationen als Fehler oder `INDETERMINATE` behandeln, nicht als stillen Erfolg. (Unresolved shipped targets sind Fehler; fehlende externe Modelle und nicht unterstützte Value-Prüfungen erscheinen als `INDETERMINATE`; `ValidationReport.state` stellt die vier aggregierten Zustände bereit, Requirements bleiben noch nicht einzeln klassifiziert.)
- [x] Die dokumentierten Index-False-Positives bei Value-Abhängigkeiten, semantischen Value-Inhalten, Methodenargumenten und `MethodDeclarationId` sind durch resolved-identity-Vergleiche und synthetische Reindex-Tests behoben; offizieller Companion-/Showcase-Integrationstest wurde nach Initialisierung des gepinnten Submoduls erfolgreich ausgeführt.
- [x] Jede Regel mit Quellenverweis, Spezifikationsversion, Diagnose, positiven und negativen Tests versehen — für den implementierten Validator-Umfang: `docs/requirement-matrix.md` (Klausel + Edition, Diagnosen mit Bucket, Positiv-/Negativ-/Grenztests) plus Frische-Gate `tests/test_requirement_matrix.py`; die Scope-/Governance-Matrix und die Kandidaten-Zeilen mit offener Klauselzuordnung bleiben in `docs/conformance-scope.md` §6/§7 geführt.

**Status:** UMSETZUNGSSEITIG ABGESCHLOSSEN (sichtbare Teilabnahme) für die statisch entscheidbaren Regeln. Statische Validatorblöcke einschließlich NamespaceMetadata-Wert, Model/RequiredModel-Versionsregeln, Object-/Method-TypeDefinitionen, ReferenceType-Constraints, IsAbstract-Evidenz, EventNotifier-Bedingungen, Method-/ModellingRule-Kardinalitäten, Structure/Enum/Union/OptionSet-Basen, erweiterten Value-Encodings, der Part-6-F.3-Feldregeln und der §6.4.4.3-Case-2-Rule-Retention sind implementiert und mit synthetischen Fällen sowie dem gepinnten Official-Korpus lokal getestet. Die editionsgebundene Requirement-Matrix für den implementierten Validator-Umfang (`docs/requirement-matrix.md`, Frische-Gate `tests/test_requirement_matrix.py`) stellt die Klausel→Diagnose→Test-Rückverfolgbarkeit her. Nicht abgeschlossen sind die vollständige Part-Matrix über den Validator-Umfang hinaus, verbleibende nicht unterstützte Encoding-Fälle und editionssichere Kompatibilitätsauswahl; die unabhängige normative Gegenprüfung ist als Phase-4-Gate eingeplant.

**Abnahmeblocker:** Die unabhängige Semantic-Validator-/Domain-Review-Gegenprüfung ist als Phase-4-Abnahme-Gate eingeplant (Phase 4 heißt buchstäblich „Unabhängige Gegenprüfung und Referenzkorpus") und blockiert den Phase-3-Commit nicht. Binäre ExtensionObjects, verbleibende Struktur-/Union-/OptionSet-Value-Semantik und die vollständige ReferenceType-Constraintmatrix sind offen bzw. explizit `INDETERMINATE`. Phase 3 wird als sichtbarer Teilabschluss mit dokumentierten Lücken committet; die vollständige Konformitätsfreigabe bleibt bis Matrix-Abschluss und Phase-4-Gegenprüfung gesperrt.

**Aktuelle Verifikation (2026-12-20):** Ruff erfolgreich; strict mypy erfolgreich (72 Module); vollständige Coverage-Suite `1203 passed, 1 skipped`, Branch-Coverage `92.86%` (Minimum 92 %); `git diff --check` ohne Weißraum-Fehler (nur vorhandene Zeilenenden-Warnungen). Mit dem gepinnten `UA-Nodeset`: `tests/integration/companion_models.py` `6 passed`; Demo-Schritte im Full-Suite-Test erfolgreich. Die NodeClass-Checks decken den gesamten gepinnten Korpus (7221 Knoten) plus die Beispiel-Korpora ohne Fundstellen ab; sie haben eine semantisch inkonsistente Fixture aufgedeckt (`MSSControllerInstance` war als ObjectType mit `HasTypeDefinition`/`HasSubtype` deklariert) und diese auf die korrekte Instanzform (`UAObject`, nur `HasTypeDefinition`) berichtigt. Die F.3-Feldregeln wurden über alle 19 XML-Dateien geprobt: 0 SymbolicName- und 0 Locale-Fehler; `ReleaseStatus` an InstanceDeclarations erscheint nur 5× im alten offiziellen 1.04-Korpus und wird tri-state behandelt. Der §6.4.4.3-Case-2-Check wurde über den Showcase-Korpus geprobt (2310 Trigger, 0 Table-21-Widersprüche, 26 bewusst nicht geflagte Rule-Entfernungen an Blatt-Deklarationen) und bleibt am Korpus sauber. Die neue §7-Quell-/Zielklassen-Matrix wurde über demo5 (6228 Knoten), Showcase (7221 Knoten) und das 1.04-Example-Eingabeset von demo1 (6655 Knoten) geprobt: 0 Fehler; einzige Abweichung sind die dokumentierten `GENERATESEVENT_SOURCE_CLASS_DEVIATION`-Warnings an den Object-„Messages“-Quellen des offiziellen MachineTool-Korpus (Phase-4-Entscheidung); HasInterface-Lineages bleiben entscheidbar, weil die 1.04-Interface-ObjectTypes abgeleitet sind und die Korpora `BaseInterfaceType` deklarieren — ohne Deklaration meldet der Check `INDETERMINATE` statt zu raten. Die neuen §7.22–§7.30-DataTypeRefinement-/HasStructuredComponent-Checks wurden über dieselben drei Korpora geprobt: 0 Fehler und 0 neue Fundstellen — die Deklarationskanten des 1.05-Core bestehen die Regeln über die Standard-Lineage-Anker (Quellen i=19820/i=19822, Ziel-Typdeklarationen i=63), ohne weitere Deklarationen zu verlangen. Die Fixture `tests/data/ua_base.xml` wurde dabei berichtigt: `MachineType --HasComponent--> JobManagementType` (ObjectType-Ziel, §7.7-Verletzung) ist jetzt eine Instanzdeklaration `MachineType --HasComponent--> JobManagement (UAObject) --HasTypeDefinition--> JobManagementType`. Die neuen §7.17/§7.18-Regeln (Quellklassen inkl. ObjectType-/InstanceDeclaration-Ausnahme, HasNotifier-Quellregel, Familien-Zyklen) wurden synthetisch getestet und über dieselben drei Korpora geprobt: der offizielle Korpus deklariert i=36 HasEventSource, nutzt es aber nie, daher bleiben die Korpus-Tallies identisch (nur die bekannten `GENERATESEVENT_SOURCE_CLASS_DEVIATION`-Warnings); die alte name-basierte Notifier-Prüfung wurde durch die id-keyed Arm-Matrix ersetzt und meldet den SubscribeToEvents-Bit jetzt dedupliziert pro Quelle und Familienmitglied statt pro geschriebener Referenz. Die neue Constraint-Vererbung (§5.3.3.3(3)) wurde über einen Vendor-Subtype-Probe über alle drei Korpora geprüft: sieben Vendor-ReferenceTypes mit Standard-Ahnen (DI/IA), einzige tatsächlich genutzte ist `ConnectsTo` (4 Kanten pro Korpus) mit abstrakter Ahne i=32/33 ohne Matrix-Arm — die Korpus-Tallies bleiben dadurch identisch; die Vererbung selbst ist durch vier neue Tests gedeckt (HasComponent-Ziel-/Quellregeln, Event-Quellfamilie inkl. vererbter InstanceDeclaration-Ausnahme, `SUBTYPE_CONSTRAINT_INDETERMINATE` bei nicht abschließbarer Kette, Abstrakt-Ahne ohne Arm + Name-only ohne Rateversuch). Die Vererbung wurde anschließend auf die §7.22–§7.30-Refinement-Familie und HasProperty ausgedehnt (§5.3.3.3(3) vollständig): Vendor-Subtypen teilen in der Refinement-Familie Kardinalitäts- und Duplikations-Namespace und werden über die nächste Standard-Ahne gegengeprüft (`_policed_type_label` labelt inherited-Befunde mit dem Vendor-Namen), `_is_has_property_reference` folgt der HasProperty-Regel in Vendor-Subtypen; Korpus-Probe unverändert (keine Vendor-Subtypen der Refinement-Familie in den Korpora), zwei neue Tests (Refinement-Quellregel + geteilte Kardinalität über distinct Targets — Kanten-Dedup zählt doppelt geschriebene Kanten zusammen; HasProperty-Zielregel vererbt); Suite `1195 passed` / `92.66%`, neue Regionen voll abgedeckt. Anschließend sind die Value-/Argument-Restfälle (Zeile 107) pro Kategorie auf sichtbar `INDETERMINATE` gepinnt: acht neue Tests in `TestIndeterminateValueEvidence` decken binary/fehlende ExtensionObject-Bodies, fehlende HasEncoding-Beziehung, abstrakte DataTypes und nicht unterstützte Ränge, Union-/Structure-Feldsemantik, Enumeration-Mitgliedschaft ohne Werte, decodierbare OptionSet-Bits (neues `VALUE_OPTIONSET_SEMANTICS_INDETERMINATE`, mit Grenze ohne Marker) und externe/ungeladene Argument-DataTypes ab; die OptionSet-Marker-Region ist voll abgedeckt, die Korpus-Tallies bleiben unverändert (keine OptionSet-Werte in den Korpora). Abschließend wurde die editionsgebundene Requirement-Matrix für den Validator-Umfang angelegt: `docs/requirement-matrix.md` listet je Anforderung-ID Klausel (Part + eingefrorene Ausgabe), Scope-/Default-/Nichtanwendbarkeitsbegründung, alle 215 stabilen Finding-Codes mit Berichts-Bucket und die Positiv-/Negativ-/Grenztests; `tests/test_requirement_matrix.py` extrahiert den Code-Inventor per AST (inkl. lokaler Finding-Variablen, IfExp-Code-Wahl und des `_finding`-Helpers aus `validator/instances.py`) und verlangt lückenlose Auflistung — ein neuer Code ohne Matrixzeile schlägt fehl. Die Matrix-Tests bestehen; `docs/conformance-scope.md` §6 verweist auf die Matrix als Phase-3-Ergänzung.

**Abnahme:** Für jede anwendbare normative Anforderung existiert eine geprüfte Regel oder eine dokumentierte Nichtanwendbarkeit; fehlende Informationen können kein `PASS` erzeugen. Für den implementierten Validator-Umfang ist die Rückverfolgbarkeit jetzt hergestellt: `docs/requirement-matrix.md` deckt jede emittierte Diagnose (215 Codes, Frische-Gate) mit Klausel, Edition, Scope-/Nichtanwendbarkeitsbegründung und Tests ab, und nicht geladene/nicht unterstützte Evidenz erscheint als benanntes `INDETERMINATE` statt still als Erfolg. VOLLSTÄNDIG erreicht ist die Anforderung weiterhin nicht: die Klauselzuordnung der Kandidaten-Zeilen (`SEM-ID-001`/`SEM-EXTERNAL-001`/`SEM-DUP-001`), die vollständige Part-Matrix über den Validator-Umfang hinaus und die unabhängige Gegenprüfung (Phase-4-Gate) stehen aus.

## Phase 4 — Unabhängige Gegenprüfung und Referenzkorpus

**Priorität:** Hoch · **Aufwand:** L–XL · **Zeitrahmen:** 2–4 Monate, parallel zu Phase 2/3

- [ ] Versionierten Referenzkorpus aus offiziellen OPC-UA-Nodesets, relevanten Companion Nodesets und synthetischen Grenzfällen anlegen.
- [ ] Gültige und ungültige Beispiele für jede normative Regel aufnehmen.
- [ ] Reale, anonymisierte Fehlerfälle aus industriellen Integrationen ergänzen.
- [ ] Gegenprüfung mit mindestens zwei unabhängigen Implementierungen/Validatoren einrichten, soweit diese den jeweiligen Umfang unterstützen.
- [ ] Jede Abweichung klassifizieren und dokumentiert entscheiden: Linker-Fehler, Fremdvalidator-/Scope-Unterschied, Editionsunterschied oder nicht normative Empfehlung.
- [ ] Erwartete Resultate und Korpusstände versionieren; Änderungen am Korpus müssen reviewbar sein.

**Abnahme:** Alle unterstützten offiziellen Referenzdateien bestehen die definierten Gates; ungeklärte normative Abweichungen blockieren eine Konformitätsfreigabe.

## Phase 5 — Sicherheit, Robustheit und Skalierung

**Priorität:** Hoch · **Aufwand:** M–L · **Zeitrahmen:** 1–3 Monate

- [ ] DOM-XML-Parsing gegen Dateiveränderungen absichern: Größenlimit während des Lesens am geöffneten Handle durchsetzen, nicht ausschließlich vorab über `stat()`.
- [ ] Tests für wachsende/ausgetauschte Dateien auf DOM- und Streaming-Pfad ergänzen.
- [ ] Ressourcenbudgets definieren und validieren: Gesamtgröße aller Eingaben, Nodes, References, Definitionsfelder, Reportgröße und Laufzeit.
- [ ] Bei Ressourcengrenzen kontrolliert mit verständlicher Diagnose abbrechen.
- [ ] Merged Export atomar schreiben (temporäre Datei im Zielverzeichnis, danach atomarer Replace); Verhalten bei Abbruch und vollem Datenträger testen.
- [ ] Pipeline-Performance-Hotspots beheben:
  - [ ] `closure.ids()` in `pipeline.py` einmalig berechnen statt innerhalb der Node-Schleife.
  - [ ] Hierarchie-Zyklusprüfung bündeln oder memoizen, wenn Benchmarks den Hotspot bestätigen.
  - [ ] Nodes für Split-Export einmal vorpartitionieren statt pro Namespace das Gesamtmodell neu zu scannen.
  - [ ] Doppelte semantische Validierung vermeiden oder den zusätzlichen Sicherheitsgewinn belegen.
- [ ] End-to-End-Zeit- und Speicherbenchmarks ergänzen: große Modelle, viele Eingabedateien, viele Namespaces, tiefe Hierarchien und große Diffs.
- [ ] Thread-Sicherheit und Isolation des globalen XML-Parserobjekts prüfen und mit Konkurrenztests absichern.

**Abnahme:** Ressourcenlimits gelten über den gesamten Lauf; Export bleibt bei Fehlern konsistent; Benchmarks und Grenzwerte basieren auf repräsentativen Daten.

## Phase 6 — Release-Prozess und Industriestandard-Adoption

**Priorität:** Hoch · **Aufwand:** L–XL · **Zeitrahmen:** fortlaufend

- [ ] PyPI-Publish an den vollständigen Release-Gate koppeln: Tests, Ruff, mypy, offizielle Integration, Demo-Artefakte, Benchmark und Container.
- [ ] Gebautes Wheel in einer sauberen Umgebung installieren und ausführen; nicht nur editable/source-basierte Installation testen.
- [ ] Abhängigkeiten regelmäßig auf Sicherheitslücken prüfen; Update- und Notfallprozess dokumentieren.
- [ ] SBOM, Container-/Artefaktprüfung und Provenienz für Releases ergänzen.
- [ ] Versionierte JSON-Schemas für Diff-Report und Split-Manifest veröffentlichen und CI-Vertrags-Tests ergänzen.
- [ ] Öffentliche Konformitätsmatrix, unterstützte Spezifikationsausgaben, offene Einschränkungen und Änderungsverlauf pro Regel veröffentlichen.
- [ ] Integrationen mit Modellierungswerkzeugen, OPC-UA-Stacks und CI-Plattformen aufbauen.
- [ ] Industrielle Pilotnutzer gewinnen; anonymisierte Fehlerfälle mit Einverständnis in Korpus und Regressionstests aufnehmen.
- [ ] Bus-Faktor reduzieren: mindestens einen weiteren aktiv reviewenden Maintainer aufbauen und Release-/Security-Verantwortung teilen.
- [ ] Regelmäßigen unabhängigen Architektur-, Sicherheits- und Konformitätsreview etablieren.

**Abnahme:** Releases bestehen denselben öffentlichen Qualitätsprozess; mehrere unabhängige Organisationen verwenden das Tool produktiv; mindestens zwei Maintainer können Freigaben und Sicherheitskorrekturen tragen.

---

## Übergreifende Release-Gates

- [ ] 100 % der anwendbaren normativen Anforderungen des freigegebenen Scopes sind in der Konformitätsmatrix erfasst.
- [ ] Jede Anforderung ist auf Implementierung, Test und Spezifikationsversion rückführbar.
- [ ] 100 % des unterstützten offiziellen Korpus besteht die vereinbarten Gates.
- [ ] Keine ungeklärte normative Abweichung zu unabhängigen Prüfquellen.
- [ ] Kein stilles Raten bei mehrdeutigen oder unvollständigen Eingaben.
- [ ] Keine stillen Exportverluste; schema-valide und semantisch geprüfte Ausgaben.
- [ ] Keine offenen kritischen/hohen Sicherheitsbefunde im unterstützten Input-/Exportpfad.
- [ ] Vollständige CI-Gates sind erfolgreich, bevor ein Paket veröffentlicht wird.
- [ ] Konformitätsaussagen nennen immer Scope, Spezifikationsstand und ausgeschlossene/nicht entscheidbare Bereiche.

## Bereits im Projekt vorhandene Grundlagen

- [x] Zentrale gehärtete XML-Eintrittsstelle in `src/nodeset_linker/utils/xml.py` und hostile-XML-Tests.
- [x] Semantische Identität über Namespace-URI statt Dokumentindex.
- [x] Striktes YAML-Config-Schema mit unbekannten Schlüssel ablehnend.
- [x] Split-Bundle-Pfadprüfung gegen Traversal.
- [x] Cross-Plattform-CI, Branch-Coverage-Gate, Ruff/mypy und Companion-Model-Integration.
- [x] Dokumentierte Sicherheits- und Diff-Grenzen.

## Bekannte offene Punkte aus der Architekturprüfung

- [ ] `repository/model.py::_same_semantics()` vergleicht derzeit nicht alle semantisch relevanten Felder.
- [ ] `pipeline.py` baut Closure-ID-Mengen wiederholt innerhalb einer Schleife auf.
- [ ] DOM-Größenlimit wird vor dem Parse geprüft; der Streaming-Pfad erzwingt es zusätzlich während des Lesens.
- [ ] Merged Export schreibt direkt in den Zielpfad und ist nicht atomar.
- [ ] Validator führt bei großen/überlappenden Hierarchien wiederholte Traversierungen durch.
- [ ] Split-Export scannt das Gesamtmodell pro Namespace erneut.
- [ ] Semantische Prüfung läuft im normalen Exportpfad doppelt.
- [ ] Dokumentierte False Positives/Lücken betreffen Value- und Methodensignaturen bei umindizierten Dokumenten.
- [ ] Diff validiert Eingaben nicht automatisch in jedem Modus; ungelöste Referenzziele können ohne explizite Validierung in einen Vergleich gelangen.
- [ ] JSON-Vertrag hat noch kein veröffentlichtes Schema.
- [ ] Release-Workflow ist nicht sichtbar an alle separaten CI-Qualitätsjobs gekoppelt.
