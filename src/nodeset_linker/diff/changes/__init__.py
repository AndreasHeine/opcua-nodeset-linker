"""The comparison half of the semantic diff engine.

:mod:`nodeset_linker.diff.engine` pairs two models and decides what a release report shows;
the modules here carry the comparisons themselves, one responsibility each:

``common``
    Identity, labels and lookups every other module needs, plus the reference-name sets.
``entries``
    Pairing moves (§3.2.17) and the verdicts for added and removed nodes (§3.2.1-§3.2.16).
``nodes``
    Attribute, modelling-rule, variable and method changes (§3.2.4-§5).
``references``
    Added and removed references and how their targets are named (§3.2.11-§3.2.14).
``hierarchy``
    Supertypes, type definitions and interface gaps (§3.2.9-§3.2.15).
``definitions``
    Structure fields, enum values, OptionSet bits and Union alternatives (§7.9, §10).
``metadata``
    Namespace declarations, release metadata and merge conflicts (§11).

Nothing here reads XML: identity is ``(namespaceUri, identifier, serverUri)`` and severity comes
only from :func:`nodeset_linker.diff.rules.verdict`.
"""
