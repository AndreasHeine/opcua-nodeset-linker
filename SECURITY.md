# Security Policy

Supported versions, what this project considers a vulnerability, and how to report one.

## Supported versions

| Version | Supported | Notes |
| --- | --- | --- |
| `0.6.0-alpha` and later `0.x` alphas | Yes | The pre-1.0 line. Only the newest alpha is supported; fixes ship in the next alpha, not backported. |
| `1.0.x` | Yes | First stable release. Security fixes ship in patch releases on the current minor. |
| `1.1.x` and later minors | Yes, until 6 months after the next minor ships | Older minors are dropped once a newer minor is released. |
| Anything before `0.6.0-alpha` | No | The parser hardening and the export refusal behaviour are not present there. |

Python: 3.12 and 3.13 are supported and are the versions CI runs (Linux, Windows, macOS). A Python
release is dropped when it reaches end-of-life upstream; that is a `minor` bump, not a patch.

## What counts as a vulnerability

The threat model is a *hostile NodeSet*: a file from an untrusted source that is fed to the CLI or
the library, and a CI pipeline that trusts the exit code and the report. So the security boundary is
the input path and the verdict, not the network.

Report these as vulnerabilities:

1. **Hardening bypass in the XML layer.** Any path that parses XML without `nodeset_linker.utils.xml`
   — a raw `lxml.etree.parse`/`fromstring`/`iterparse` call site in `src/` or `scripts/` — or that
   resolves entities, loads or validates a DTD, or reaches the network while parsing. Entity
   expansion, external entities (`SYSTEM`/`PUBLIC`) and DTD fetches must stay inert.
2. **Memory exhaustion.** A document accepted within the 64 MiB cap (`MAX_XML_BYTES`) that expands
   beyond a bounded working set, or a stream that reads past the cap. The cap is checked before
   parsing and chunk-by-chunk while streaming (`--stream`); neither may be relaxed implicitly.
3. **Silent data loss on export.** `NodeSetExporter` must *refuse* a write it cannot complete
   (`dropped` identifiers) and record class-illegal attributes (`omitted`). An export that drops or
   rewrites a declaration without saying so — including with `validate=False` — is a vulnerability,
   because a reduced NodeSet is shipped into production servers.
4. **A gate that reports success on a blocking finding.** `--fail-on-breaking`, the release verdict
   and the exit codes are what a CI job trusts. A breaking finding exiting 0, a rule id that
   silently downgrades to `BP-Change-Neutral`, or a `--waive` that removes a breaking finding from
   the report instead of marking it, defeats the whole purpose of the tool.
5. **Path traversal through a bundle.** Manifest entries of a split-export bundle must resolve inside
   the bundle directory (`repository/bundle.py`); a manifest pointing outside it is a vulnerability.

Not vulnerabilities: a model that is semantically wrong, a reduction that keeps too many nodes, a
report that is verbose, or a rule severity a reviewer disagrees with. Those are correctness and
policy questions — open an issue.

## Reporting

Report by email to **security@opcua-nodeset-linker.invalid** — replace this address with the
maintainer's real one before 1.0 (see `docs/semantic-diff.md` §8). Prefer a private
[GitHub security advisory](https://github.com/AndreasHeine/opcua-nodeset-linker/security/advisories/new)
when you can: it keeps the fix coordinated and lets a CVE be assigned.

Include the input document (or a minimal reproducing NodeSet), the command or library call, the
version from `nodeset-linker --version`, and what the run should have done instead. Expect a reply
within 3 business days; a fix ships in the next alpha or patch release, and an advisory is published
when the fix is out.

## Hardening that is verified by the test suite

- One hardened parser: entity and DTD declarations stay unresolved, no network access, a 64 MiB cap
  checked before parsing and while streaming (`utils/xml.py`).
- `tests/test_hostile_xml.py` asserts entity bombs stay unexpanded, XXE never reads a file, external
  DTDs are never fetched, oversized documents are refused on both paths, and libxml2's nesting-depth
  limit surfaces as a `ParseError`.
- `tests/test_streaming_parse.py` scans the sources for XML parse entry points outside
  `utils/xml.py`, so a bypass cannot be added quietly.
- `tests/test_property_invariants.py` asserts an export ships exactly what it retained and stays
  self-contained, and that identity is `(namespaceUri, identifier, serverUri)` — not bytes of XML.

See also [docs/semantic-diff.md](docs/semantic-diff.md) §5 for what the diff does *not* yet check,
and [docs/best-practices-alignment.md](docs/best-practices-alignment.md) for clause coverage.
