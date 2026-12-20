# ADR-0001: Scope der OPC-UA-Nodeset-Konformitätsprüfung

- **Status:** Angenommen als Entwicklungs- und Release-Planungsbaseline
- **Entschieden am:** 2026-12-20
- **Entscheidungsinhaber:** Projektmaintainer
- **Geltungsbereich:** Erste vollständige Konformitätsfreigabe des `opcua-nodeset-linker`
- **Detail- und Matrixdokument:** [`docs/conformance-scope.md`](../conformance-scope.md)

## Kontext

„100 % OPC-UA-konform“ ist ohne Spezifikationsedition und Prüfbereich nicht prüfbar. OPC UA besteht aus mehreren Parts mit unabhängig versionierten Ausgaben. XSD-Konformität weist nicht automatisch semantische Konformität nach; die Validierung eines statischen Nodesets ist außerdem keine Runtime-/Serverkonformitätsprüfung.

Der Repository-Stand enthält ein gebündeltes `UANodeSet.xsd` mit `Model Version 1.05.04` und `PublicationDate 2024-12-01`. Die Paketdatei und das Testfixture haben SHA-256 `633289e6cf4a58c6636bcc6fae9bd31afe8c6f475cdc2555cd3d2679c94529c7`. Das XSD stammt laut Dateiheader aus dem OPC Foundation `UA-Nodeset`-Repository. Der Repository-Gitlink für dieses Submodule ist `2173932ca3cf71d23488a0c3412e6beb2297683d`.

Die offiziellen OPC-Referenzseiten wurden am 2026-12-20 geprüft. Sie listen für den relevanten Modell-/Nodeset-Bereich die folgenden aktuellen Ausgaben:

- OPC 10000-3, Address Space Model, Version 1.05.06, veröffentlicht 2025-10-22;
- OPC 10000-5, Information Model, Version 1.05.06, veröffentlicht 2025-10-22;
- OPC 10000-6, Mappings, Version 1.05.07, veröffentlicht 2026-04-15.

Die Ausgaben und erste normative Klauselanker sind in [`docs/conformance-scope.md`](../conformance-scope.md) verlinkt. OPC 11030 v1.03.03 erklärt sich selbst als Best-Practice-Leitlinie und nicht als formale Spezifikation.

## Entscheidung

1. **Erster vollständiger semantischer Zielstand:** OPC 10000-3 1.05.06, OPC 10000-5 1.05.06 und OPC 10000-6 1.05.07. Versionen werden pro Part geführt; die Kurzbezeichnung „OPC UA 1.05.07“ wird nicht als gemeinsamer Versionsstand aller Parts verwendet.
2. **Implementierter XSD-Baseline-Stand bis zur gezielten Aktualisierung:** die gehashte, im Repository gebündelte `UANodeSet`-XSD-Datei, Model Version 1.05.04 / PublicationDate 2024-12-01. In Phase 2 ist explizit zu entscheiden, ob sie den festgelegten Part-6-Zielstand vollständig abdeckt oder aktualisiert werden muss.
3. **Prüfumfang:** statische Nodeset-Serialisierung und normative Modellsemantik, die im Nodeset repräsentiert und mit den gepinnten Quellen prüfbar ist. Keine Aussage über OPC-UA-Server-/Client-Runtime, Services, Session-/Security-Verhalten oder Produktzertifizierung.
4. **Legacy:** bestehende Parser-Kompatibilität bleibt für Analyse/Migration erhalten und ist sichtbar zu diagnostizieren. Sie zählt nicht als Strict-Conformance-Pass. Ein späterer expliziter Strict-Modus verlangt Schema- und normative Prüfung; die bestehenden Defaults dürfen nicht still gebrochen werden. Export bleibt schema-strikt und darf keine nicht gemeldeten Verluste enthalten.
5. **Profile:** OPC 11030 wird separat als nicht-normatives Best-Practice-Profil geführt. Companion Specifications werden nur als einzeln benannte und versionierte Profile unterstützt.
6. **Ergebnismodell:** `PASS`, `FAIL`, `WARNING`, `INDETERMINATE`; nicht geprüfte oder nicht entscheidbare Anforderungen gelten nicht als bestanden.
7. **Kommunikation:** Der Zielstand ist kein aktueller Konformitätsnachweis. Ein öffentliches Konformitätsversprechen ist erst zulässig, wenn die anwendbare Anforderungsmatrix vollständig ist, Tests bestehen, offene normative Abweichungen geschlossen und unabhängige Prüfungen dokumentiert sind.

## Konsequenzen

- Anforderungen werden pro Part, Edition und Klausel in der Konformitätsmatrix erfasst.
- Änderungen am Scope oder an öffentlichen Regel-/JSON-Verträgen benötigen einen nummerierten ADR in `docs/adr/`.
- Die aktuellen Validator-Gaps in `docs/conformance-scope.md` sind nach dieser Entscheidung keine still akzeptierten Ausnahmen; sie sind Folgearbeiten und blockieren eine vollständige Konformitätsfreigabe.
- Das unveränderte Akzeptieren einer Legacy-Eingabe und die erfolgreiche Ausgabe eines XSD-validen Dokuments dürfen nicht zu einem semantischen `PASS` hochgestuft werden.

## Alternativen

- **Alle OPC-UA-Parts und alle historischen/future Ausgaben pauschal unterstützen:** abgelehnt, weil der Scope nicht endlich und nicht belegbar wäre.
- **Eine einzige „1.05.x“-Versionsangabe für alle Parts verwenden:** abgelehnt, weil Part 6 derzeit eine andere Ausgabe hat als Parts 3 und 5.
- **XSD 1.05.04 als Beweis der vollen Konformität zur neuesten Part-6-Ausgabe verwenden:** abgelehnt, weil XSD-Validierung nicht die vollständige normative Semantik abdeckt und die genaue Editionsabdeckung erst nachzuweisen ist.
- **OPC 11030 als normative Core-Spec-Abdeckung zählen:** abgelehnt, weil OPC 11030 sich selbst als Leitlinie, nicht als formale Spezifikation, bezeichnet.

## Governance

- Jeder Scope-/Edition-/Regeländerungsvorschlag erhält einen nummerierten ADR mit Status und Releaseauswirkung.
- Jede normative Regel benötigt Quellenklausel, Gegenbeispiele und Tests.
- Unabhängige fachliche Prüfung wird als eigener Matrixstatus erfasst; ohne sie wird keine unabhängige Konformitätsaussage getroffen.
- Eine spätere Änderung des eingefrorenen Zielstands erfordert ein aktualisiertes Korpus, erneute Abdeckungsprüfung und einen neuen ADR.
