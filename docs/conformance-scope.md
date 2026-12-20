# OPC UA Nodeset-Konformitätsumfang — Scope-Entscheidung

**Status:** Initiale Scope-Entscheidung für die Entwicklung; keine Konformitätsfreigabe.

**Entscheidungsstand:** 2026-12-20. Die Spezifikationsausgaben unten sind der eingefrorene Zielstand für die erste vollständige Konformitätsfreigabe.
**Zweck:** Einen prüfbaren, editionsgebundenen Scope für Nodeset-Validierung definieren und bestehende Fähigkeiten von offenen Nachweisen trennen.

## 1. Ziel und Grenzen des Anspruchs

Der Linker soll die statische Validierung und Analyse von OPC-UA-Nodeset-Dokumenten unterstützen. Eine Konformitätsaussage gilt immer nur für:

1. einen festgelegten Spezifikationsstand,
2. einen festgelegten Dokument-/Modellumfang,
3. die darin anwendbaren Anforderungen und
4. die tatsächlich durch Tests und unabhängige Prüfungen belegten Funktionen.

Ein bestandenes XSD ist kein Nachweis vollständiger semantischer Konformität. Ebenso bedeutet eine semantische Prüfung eines Nodesets keine Konformität eines OPC-UA-Servers, seiner Services, Sicherheitskonfiguration oder Laufzeit.

## 2. Belastbarer Ausgangspunkt im Repository

### 2.1 `UANodeSet`-Schema

Das gebündelte `src/nodeset_linker/data/UANodeSet.xsd` nennt in seiner `Model`-Annotation:

- `Version="1.05.04"`
- `PublicationDate="2024-12-01T00:00:00Z"`

Die Paketkopie und das Testfixture `tests/data/schema/UANodeSet.xsd` haben beide SHA-256 `633289e6cf4a58c6636bcc6fae9bd31afe8c6f475cdc2555cd3d2679c94529c7`. Der Repository-Gitlink für `UA-Nodeset` ist auf `2173932ca3cf71d23488a0c3412e6beb2297683d` gepinnt; das offizielle Upstream-XSD ist unter [dieser unveränderlichen Revision](https://raw.githubusercontent.com/OPCFoundation/UA-Nodeset/2173932ca3cf71d23488a0c3412e6beb2297683d/Schema/UANodeSet.xsd) abrufbar. Die Submodule-Arbeitskopie war in der Phase-0-Umgebung nicht initialisiert; daher dokumentiert der Hash den tatsächlich verwendeten Paket-/Testinhalt, während eine spätere Änderung des XSD zusätzlich gegen den Upstream-Blob geprüft werden muss.

Der Export validiert gegen das Paket-XSD (`src/nodeset_linker/utils/schema.py`); die CLI-Eingangsvalidierung gegen ein XSD ist dagegen explizit über `validate --schema` wählbar (`src/nodeset_linker/cli/main.py`).

**Entscheidung — implementierter Schema-Baseline-Stand:** genau dieses gehashte `UANodeSet`-Schema, Model Version 1.05.04 / PublicationDate 2024-12-01. Das ist der heute belegte XSD-Stand, nicht die Behauptung einer vollständigen semantischen Konformität. Die erste vollständige Freigabe muss außerdem alle Anforderungen aus Part 6 1.05.07 erfüllen; ob das vorhandene Schema dafür unverändert ausreicht, ist in Phase 2 explizit zu verifizieren.

### 2.2 Semantische Quellen

Die Implementierung und Architektur verweisen unter anderem auf OPC 10000-3, OPC 10000-5 und OPC 10000-6. Die offiziellen Referenzseiten wurden am 2026-12-20 geprüft und listen folgende aktuelle Ausgaben:

| Part | Titel | Auf der offiziellen Referenzseite gelistete aktuelle Ausgabe | Quelle |
| --- | --- | --- | --- |
| OPC 10000-3 | Address Space Model | 1.05.06, veröffentlicht 2025-10-22 | [OPC Reference Part 3](https://reference.opcfoundation.org/Core/Part3/v105/docs/) |
| OPC 10000-5 | Information Model | 1.05.06, veröffentlicht 2025-10-22 | [OPC Reference Part 5](https://reference.opcfoundation.org/Core/Part5/v105/docs/) |
| OPC 10000-6 | Mappings | 1.05.07, veröffentlicht 2026-04-15 | [OPC Reference Part 6](https://reference.opcfoundation.org/Core/Part6/v105/docs/) |

Die Parts haben unterschiedliche Versionsnummern. Daher ist „OPC UA 1.05.x“ allein kein ausreichender Quellennachweis; jede normative Anforderung muss auf den konkreten Part, dessen Ausgabe und Klausel zurückgeführt werden. Die XSD-Annotation `1.05.04` ist die Version des gebündelten Schema-Modells und darf nicht automatisch als Ausgabeversion aller drei Parts interpretiert werden.

**Entscheidung — Zielstand der ersten vollständigen semantischen Konformitätsfreigabe:** OPC 10000-3 1.05.06, OPC 10000-5 1.05.06 und OPC 10000-6 1.05.07, jeweils anhand der obigen offiziellen Referenzseiten und Klausel-URLs, Stand 2026-12-20. Die Versionen werden pro Part geführt; es gibt keine pauschale „OPC UA 1.05.07“-Version für alle Parts. Dieser Zielstand ist eingefroren für die erste Implementierungs-/Testmatrix. Ein Release, das neuere normative Ausgaben unterstützen soll, benötigt eine explizite Scope-Änderung und erneute Korpusprüfung.

Das ist ein Entwicklungsziel, kein Nachweis des aktuellen Implementierungsstands. Offizielle Quellenlinks und Version/Publikationsdatum sind festgelegt; Lizenzbeschränkte Spezifikationsdokumente werden nicht ins Repository kopiert. Für jede Requirement-ID werden die konkrete offizielle Klausel-URL und Edition gespeichert. Der Scope behauptet keine Konformität, bis Matrix, Tests und unabhängige Prüfung die Release-Gates erfüllen.

### 2.3 Best Practices und Companion Specifications

`docs/spec/OPC-11030-v1.03.03.md` hält ausdrücklich fest, dass OPC 11030 eine Leitlinie und **keine formale Spezifikation** ist. Die vorhandenen Lint- und Diff-Regeln aus OPC 11030 sind daher ein separates Best-Practice-Profil und dürfen nicht als normative OPC-UA-Core-Konformität gezählt werden.

Companion Specifications erhalten keinen pauschalen „alle Companion Specs“-Status. Jede soll separat mit URI/Titel, Ausgabe, Korpus und Profilregeln aufgenommen werden.

## 3. Festgelegter Produktumfang

### Im Kernumfang

- `UANodeSet`-Dokumentstruktur gegen das exakt gepinnte Schema.
- Statische Modellsemantik, die im Nodeset repräsentiert und aus den ausdrücklich gepinnten normativen OPC-UA-Quellen prüfbar ist: Identitäten, Nodes, Referenzen, Typen, Definitionen und relevante Modell-/Namespace-Metadaten.
- Sicherer Parse-/Exportpfad sowie die Aussage, ob Eingabe oder Export innerhalb des festgelegten Schemas und semantischen Prüfumfangs liegt.

### Nicht automatisch im Kernumfang

- Vollständige Konformität eines Servers, Clients oder Produkts.
- Laufzeitverhalten, Services, Session-/Security-Verhalten und tatsächliches Instanziierungsverhalten eines Servers.
- Nicht geladene externe Modelle, sofern deren relevante Inhalte nicht bekannt sind. Solche Prüfungen müssen je Regel `INDETERMINATE` oder einen gleichwertig klaren Status liefern.
- Alle historischen und zukünftigen `UANodeSet`-Schema- und OPC-UA-Ausgaben ohne eigene Freigabe und Korpusprüfung.
- Alle Companion Specifications ohne einzeln benanntes, versioniertes Profil.
- OPC 11030 und andere Empfehlungen als normative Anforderungen.

Diese Abgrenzung schließt nicht aus, künftig weitere Profile anzubieten; sie verhindert lediglich, dass ein Nodeset-Test als weitergehende Runtime-Zertifizierung missverstanden wird.

## 4. Legacy-Kompatibilität

Die aktuelle Parserdokumentation in `docs/architecture.md` nennt unter anderem ältere Modellierungsregel-IDs, Attribut-Referenzen, ältere Definitionselemente, `UAInterface` und `srv=` als akzeptierte Eingabeformen. Akzeptieren einer Legacy-Form ist eine Parser-Kompatibilitätsfunktion und kein Beleg dafür, dass diese Form der gepinnten Schemaausgabe entspricht.

**Entscheidung für den Produktvertrag:**

- **Compatibility input bleibt der bisherige Analyse-/Migrationspfad.** Der Parser darf die in `docs/architecture.md` aufgelisteten Legacy-Formen weiter einlesen. Berichte müssen verwendete Legacy-Eingaben sichtbar machen; eine erfolgreiche Parse- oder Exportoperation ist kein Strict-Conformance-Pass.
- **Strict conformance ist ein expliziter Prüfmodus.** Er verlangt XSD-Validierung gegen die für den Scope gepinnte Schema-Datei sowie alle anwendbaren normativen Validator-Regeln. Legacy-Formen, unbekannte Anforderungen und nicht geladene, notwendige externe Modelle dürfen dort nicht still als `PASS` gelten.
- **Export bleibt schema-strikt.** Exportierte Dateien müssen gegen das Ziel-XSD validiert werden; nicht darstellbare Inhalte werden abgelehnt oder mit einem klaren Verlustbefund ausgewiesen.
- **Kompatibilität darf bestehende Defaults nicht still brechen.** Die spätere CLI/API-Einführung des Strict-Modus erfolgt explizit und rückwärtskompatibel; bis dahin zeigt das Produkt keinen vollständigen Strict-Conformance-Status an.

Das ist eine Architektur-/Produktentscheidung für die Umsetzung in späteren Phasen; es beschreibt noch keine heute vorhandene CLI-Funktion.

## 5. Ergebnisvokabular

Die folgenden Resultate sind Zielvokabular für Konformitätsprüfungen. Der aktuelle Validator verwendet noch nicht durchgängig dieses Vierer-Modell.

| Status | Bedeutung | Darf als Konformitätserfolg gelten? |
| --- | --- | --- |
| `PASS` | Anwendbare Anforderung wurde geprüft und erfüllt. | Ja, nur für diese Anforderung und Ausgabe. |
| `FAIL` | Anwendbare normative Anforderung wurde verletzt. | Nein. |
| `WARNING` | Nicht-blockierende Empfehlung, Hinweis oder explizit so klassifizierter Befund; die Regel muss ihren normativen Status nennen. | Nein als alleiniger Nachweis; separat ausweisen. |
| `INDETERMINATE` | Prüfung nicht möglich, z. B. benötigtes externes Modell fehlt oder die Eingabe liegt außerhalb des unterstützten Scopes. | Nein. |

„Nicht geprüft“ ist keine erfolgreiche Prüfung. Nichtanwendbarkeit ist im Anforderungskatalog zu begründen und nicht mit `PASS` zu verwechseln.

## 6. Startmatrix — Bestandsaufnahme, noch kein Vollständigkeitsnachweis

**Statusdefinition:** `inventarisiert` bedeutet, dass die aktuelle Implementierung oder Dokumentation lokalisiert wurde. Es bedeutet nicht, dass die normative Klausel bereits vollständig gemappt oder unabhängig verifiziert wurde.

| ID | Bereich / Prüfgegenstand | Quelle / Version | Implementierung / Tests im Repository | Status und offene Arbeit |
| --- | --- | --- | --- | --- |
| `SER-XSD-001` | Gebündeltes `UANodeSet`-XSD pinnen | Paket-XSD Model Version 1.05.04, PublicationDate 2024-12-01; Upstream-Gitlink `2173932ca3cf71d23488a0c3412e6beb2297683d`; lokale SHA-256 siehe §2.1 | `src/nodeset_linker/data/UANodeSet.xsd`; `utils/schema.py`; Schema-/Exporttests | `Baseline gepinnt`; Abdeckung des Part-6-Zielstands 1.05.07 noch unabhängig zu verifizieren |
| `SER-XSD-002` | Eingabe gegen ausgewählte XSD-Version prüfen | Gepinnte XSD-Baseline gemäß `SER-XSD-001` | CLI-Option `validate --schema`; Ausgaben werden beim Export gegen Paket-XSD geprüft | `teilweise`; Eingangs-XSD-Validierung ist opt-in; vollständige Modus-/Korpusabdeckung offen |
| `SER-MODELVERSION-001` | `ModelVersion` für Nodesets der unterstützten Spezifikationsgeneration verlangen | OPC 10000-6 1.05.07, F.2: `ModelVersion` ist für Nodesets nach Version 1.05.03 oder neuer mandatory und muss `VersionString` entsprechen ([Quelle](https://reference.opcfoundation.org/specs/OPC-10000-6/f-2.md)) | `ModelInfo.model_version` ist optional; `UANodeSet.xsd` markiert das Attribut optional; Diff-Doku sagt, fehlende `ModelVersion` werde nicht beurteilt; keine semantische Eingangsprüfung der Syntax gefunden | `normative Lücke identifiziert`; advisory Heuristik existiert, aber kein normativer Validator-Gate |
| `SER-MODEL-URI-001` | Jedes `ModelUri` der ModelTable muss in `NamespaceUris` enthalten sein | OPC 10000-6 1.05.07, F.2 ([Quelle](https://reference.opcfoundation.org/specs/OPC-10000-6/f-2.md)) | Export schreibt ModelTable-Einträge nur bei verwendeter URI; Eingangsvalidator prüft ModelUri-Mitgliedschaft nicht explizit | `Lücke wahrscheinlich`; ungültige Eingabekombination mit XSD-/Semantiktest absichern |
| `SER-SCHEMA-ANN-001` | XML-Annotation des zugehörigen UANodeSet-XSD prüfen | OPC 10000-6 1.05.07, F.2 ([Quelle](https://reference.opcfoundation.org/specs/OPC-10000-6/f-2.md)): Annotation nennt ModelUri, ModelVersion und PublicationDate | Paket-XSD Annotation führt ModelUri, `Version` und PublicationDate, aber kein ModelVersion | `mögliche Abweichung`; Anwendbarkeit und beabsichtigte Schema-Edition des vendorten XSD fachlich bestätigen |
| `SEM-VARTYPE-001` | Genau eine `HasTypeDefinition`-Referenz je Variable und Zielklasse VariableType prüfen | OPC 10000-3 1.05.06, 5.6.2 ([Quelle](https://reference.opcfoundation.org/specs/OPC-10000-3/5.6.2.md)) | Validator prüft die Klasse des ersten gefundenen TypeDefinition-Ziels, zählt aber weder fehlende noch mehrfache Referenzen | `normative Lücke identifiziert`; Positiv-/Negativtests für Kardinalität ergänzen |
| `SEM-RT-SUPERTYPE-001` | Genau ein Supertyp je ReferenceType außer dem Root `References` prüfen | OPC 10000-3 1.05.06, 5.3.3.3 ([Quelle](https://reference.opcfoundation.org/specs/OPC-10000-3/5.3.3.3.md)) | Validator prüft fehlende Basen und Zyklen, aber keine Mehrfachvererbung; `REFERENCE_TYPE_ROOTS` lässt außerdem drei weitere namenbasierte Nodes ohne Supertype passieren | `normative Abweichung wahrscheinlich`; Regel-/Root-Semantik mit der gepinnten Part-Ausgabe gegenprüfen und Positiv-/Negativtests ergänzen |
| `SEM-MODEL-METADATA-001` | Bei deklarierter Model-URI die vorgeschriebene NamespaceMetadataType-Instanz prüfen | OPC 10000-6 1.05.07, F.2; OPC 10000-5 1.05.06, 6.3.13 ([Part 6](https://reference.opcfoundation.org/specs/OPC-10000-6/f-2.md), [Part 5](https://reference.opcfoundation.org/specs/OPC-10000-5/6.3.13.md)) | Pipeline zieht vorhandene Metadaten heran; Validator meldet fehlende Metadata derzeit nur bedingt als Warnung bei reduzierten Namespaces | `normative Lücke zu verifizieren`; vollständige Anwendbarkeit im Static-NodeSet-Umfang erfassen |
| `SEM-NS-METADATA-001` | Mandatory-Properties von NamespaceMetadataType prüfen | OPC 10000-5 1.05.06, 6.3.13 ([Quelle](https://reference.opcfoundation.org/specs/OPC-10000-5/6.3.13.md)) | Helper erkennt einzelne NamespaceMetadata-Properties; kein vollständiger Validator für die in der Definition als Mandatory markierten Properties gefunden | `normative Lücke zu verifizieren`; Objekt-/Serverkontext und Nodeset-Anwendbarkeit exakt definieren |
| `SEM-REQ-STRUCTURE-001` | RequiredModel-Einträge auf zulässige Struktur prüfen (u. a. keine verschachtelten RequiredModels) | OPC 10000-6 1.05.07, F.2 ([Quelle](https://reference.opcfoundation.org/specs/OPC-10000-6/f-2.md)) | Parser liest nur die direkte RequiredModel-Ebene; keine Ablehnung verschachtelter Einträge gefunden | `Lücke wahrscheinlich`; Eingabe muss die verbotene Struktur diagnostizieren statt sie still zu ignorieren |
| `SEM-REQ-CYCLE-001` | Zirkuläre RequiredModel-Abhängigkeiten erkennen | OPC 10000-6 1.05.07, F.2 ([Quelle](https://reference.opcfoundation.org/specs/OPC-10000-6/f-2.md)) | Modelle/RequiredModels werden eingelesen und fehlende Dependencies diagnostiziert; kein Zyklustest im Validator gefunden | `normative Lücke identifiziert`; Abhängigkeitsgraph aus ModelTableEntries prüfen |
| `SEM-ID-001` | Namespace-/Identifier-Identität von Dokumentindizes trennen | Kandidat: OPC 10000-3 1.05.06; konkrete normative Klauseln noch zu bestätigen | `models/identifiers.py`; `parser/nodeset.py`; `tests/test_property_invariants.py` | `implementiert, normative Zuordnung offen`; Klauseln und Quellartefakte verifizieren |
| `SEM-REF-001` | Referenzziele und Referenztypen prüfen | Kandidaten: OPC 10000-3 1.05.06, OPC 10000-5 1.05.06 und OPC 10000-6 1.05.07; Klauseln noch zu bestätigen | `validator/semantic.py`; Parser-, Resolver- und Validator-Tests | `teilweise`; Eingangs-Diff validiert nicht in jedem Modus automatisch; ungelöste Ziele und Prüfumfang vollständig katalogisieren |
| `SEM-HIER-001` | Referenztyp- und Subtyp-Hierarchien prüfen | Kandidaten: OPC 10000-3 1.05.06 und OPC 10000-5 1.05.06; Klauseln noch zu bestätigen | `validator/semantic.py`; `graph/engine.py`; Graph-/Validator-Tests | `teilweise`; jede normative Bedingung, Gegenbeispiele und Editionsabhängigkeiten erfassen |
| `SEM-VALUE-001` | `Value` gegen den deklarierten Datentyp und relevante Identifier prüfen | Kandidaten: OPC 10000-3 1.05.06 und OPC 10000-6 1.05.07; konkrete Anwendbarkeit/Klauseln noch zu bestätigen | Werte werden geparst und beim Export teilweise reindiziert | `bekannte Lücke`; `docs/semantic-diff.md` §5.2 dokumentiert, dass Value-vs-Datatype-Konsistenz nicht geprüft wird |
| `SEM-DUP-001` | Mehrfachdeklarationen semantisch vergleichen | Projektinvariante; normative Quellenabhängigkeit je betroffenem Feld zu klären | `repository/model.py::_same_semantics()` | `bekannte Lücke`; aktuell nicht alle semantisch relevanten Felder enthalten |
| `COMPAT-LEGACY-001` | Legacy-Inputformen gegenüber Strict-Conformance abgrenzen | Gepinnte Schemaausgabe plus Projektentscheidung in ADR-0001 | Legacyformen in `docs/architecture.md` und `parser/nodeset.py` dokumentiert | `Entscheidung getroffen`; Kompatibilität bleibt für Analyse/Migration, Strict-Modus wird explizit eingeführt; Laufzeitdiagnostik noch umzusetzen |
| `BP-11030-001` | OPC 11030 Best-Practice-Prüfungen getrennt führen | OPC 11030 v1.03.03, veröffentlicht 2026-03-23 | `lint/`, `diff/rules.py`, `docs/best-practices-alignment.md` | `separates Profil`; nicht als normative Core-Spec-Abdeckung zählen |
| `COMP-PROFILE-001` | Companion-Spec-Konformität profilweise führen | Je Companion Specification einzeln zu pinnen | Offizielle Companion-Model-Integration vorhanden; keine universelle Companion-Regelbasis | `nicht pauschal unterstützt`; pro Profil Ausgabe, normative Quellen, Korpus und Verantwortliche festlegen |

## 7. Verbindliche Matrix- und Governance-Regeln

Jeder vollständige Matrixeintrag muss mindestens enthalten:

- stabile Requirement-ID;
- normative Quelle inklusive Part, Ausgabe, Klausel und gegebenenfalls Errata;
- zitierte bzw. paraphrasierte Anforderung und Anwendbarkeitsbedingungen;
- Regel-ID und genaue Diagnose;
- Positiv-, Negativ-, Grenz- und gegebenenfalls Property-Test;
- unabhängige Prüfreferenz oder begründete Nichtverfügbarkeit;
- Status, offene Einschränkungen, Verantwortliche und Reviewdatum.

Lebenszyklusstatus für Anforderungen: `UNMAPPED`, `MAPPED`, `IMPLEMENTED`, `TESTED`, `INDEPENDENTLY_VERIFIED`, `NOT_APPLICABLE` oder `BLOCKED`. Dieser Status ist getrennt vom Laufzeitresultat `PASS`/`FAIL`/`WARNING`/`INDETERMINATE` zu führen. `PASS` ist nur nach tatsächlicher Prüfung zulässig; `INDEPENDENTLY_VERIFIED` erfordert einen externen Prüfbeleg.

Änderungen an Spezifikationsausgaben, Scope, Regelzuordnung, Severity oder öffentlichen JSON-Schlüsseln benötigen einen nummerierten ADR in `docs/adr/`, mit Status, Begründung, Alternativen, Anforderungen/Tests, Migration und Releaseauswirkung. Für jede normative Regel ist fachliches OPC-UA-Review vorgesehen. Ist kein unabhängiger Domain-Reviewer verfügbar, bleibt die Regel als nicht unabhängig verifiziert markiert; das darf nicht als vollständiger Konformitätsnachweis kommuniziert werden. Die Projektmaintainer sind für den Releaseentscheid verantwortlich.

## 8. Folgearbeiten nach Abschluss von Phase 0

Diese Aufgaben setzen die Scope-Entscheidung um und bleiben für spätere Phasen offen:

- Vollständige normative Klauselmatrix für den festgelegten Umfang erstellen und fachlich reviewen.
- XSD-Baseline gegen die offizielle Part-6-Ausgabe und den offiziellen Upstream-Blob weiter verifizieren; Änderungen nur mit Versions-/Korpusprüfung übernehmen.
- Strict-Conformance-Ergebnis und Compatibility-Input-Diagnostik implementieren, ohne bestehende Analyse-Defaults still zu brechen.
- Alle matrixseitig identifizierten Validator-/Schema-Gaps schließen und mit Positiv-/Negativtests absichern.
- Unabhängige Validatoren und offiziellen Referenzkorpus anbinden.
- Companion-Spec-Profile einzeln auswählen und versioniert pflegen.
- Vor jeder Konformitätsfreigabe vollständige Release-Gates, unabhängige Prüfung und öffentliche Konformitätsaussage nachweisen.
