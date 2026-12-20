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

- [ ] Konformitätsmatrix systematisch in normative Validator-Regeln umsetzen.
- [ ] Regeln für Identitäten, Node-Klassen, Referenzziele, Typdefinitionen, Datentypen, Referenztyp-Hierarchien, Vererbung und Zyklen vervollständigen.
- [ ] Regeln für Modellierungsregeln, verpflichtende/optionale Deklarationen, Methodenargumente und Methodensignaturen vervollständigen.
- [ ] Regeln für Structure-, Enum-, Union- und OptionSet-Definitionen vervollständigen.
- [ ] `Value`-Inhalte gegen deklarierte Datentypen und relevante Werte-/Encoding-Regeln prüfen.
- [ ] Namespace-, Model-, RequiredModel-, Versions- und External-Dependency-Regeln vollständig abdecken.
- [ ] Diff-Eingaben mit optionaler oder verpflichtender semantischer Vorvalidierung klar behandeln; ungültige Modelle dürfen nicht ungekennzeichnet als identisch erscheinen.
- [ ] Unaufgelöste Referenzziele und fehlende externe Informationen als Fehler oder `INDETERMINATE` behandeln, nicht als stillen Erfolg.
- [ ] Die in `docs/semantic-diff.md` dokumentierten False Positives bei Value-/Methoden-IDs und Index-Neunummerierung bearbeiten.
- [ ] Jede Regel mit Quellenverweis, Spezifikationsversion, Diagnose, positiven und negativen Tests versehen.

**Abnahme:** Für jede anwendbare normative Anforderung existiert eine geprüfte Regel oder eine dokumentierte Nichtanwendbarkeit; fehlende Informationen können kein `PASS` erzeugen.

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
