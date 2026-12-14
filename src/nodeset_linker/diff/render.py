"""Rendering of a semantic diff: console text, Markdown and HTML.

All three formats come from the same report structure, so a human-readable report, a
Markdown release note and an HTML artifact can never disagree with each other or with the
JSON.  ``Change.describe()`` writes the actual +/- line; renderers only add structure —
the HTML report additionally folds node sections into one collapsible block per namespace.
"""

from __future__ import annotations

import html
import re
from collections.abc import Iterator
from dataclasses import dataclass
from typing import TypeVar

from rich.markup import escape

from nodeset_linker.diff.impact import total_impact
from nodeset_linker.diff.model import (
    BreakingChange,
    NamespaceChange,
    NodeEntry,
    NodeModification,
    RenumberedNode,
    SemanticDiff,
)
from nodeset_linker.diff.release import ReleaseVerdict, release_text
from nodeset_linker.diff.rules import RuleVerdict, Severity
from nodeset_linker.diff.waivers import WaiverOutcome
from nodeset_linker.models.identifiers import ExpandedNodeId
from nodeset_linker.models.namespace import alias_from_uri

#: A report entry, so the severity filter keeps its concrete type.
EntryT = TypeVar("EntryT", NodeEntry, NodeModification, RenumberedNode)

ARROW = "→"


@dataclass(frozen=True, slots=True)
class Entry:
    """One node (or namespace) with its detail lines."""

    header: str
    details: tuple[str, ...] = ()
    #: The NamespaceUri this entry belongs to.  Only the HTML report groups by it; console
    #: and Markdown stay flat, because a terminal reader does not fold sections.
    namespace_uri: str = ""


@dataclass(frozen=True, slots=True)
class Section:
    """A titled block: summary lines and/or per-node entries."""

    title: str
    entries: tuple[Entry, ...] = ()
    plain: tuple[str, ...] = ()


def console_text(
    diff: SemanticDiff,
    *,
    impact: bool = False,
    breaking_only: bool = False,
    include_advisory: bool = True,
    release: ReleaseVerdict | None = None,
    waivers: WaiverOutcome | None = None,
    show_values: bool = False,
    summary_only: bool = False,
) -> str:
    """Plain-text report for a terminal."""
    sections = _sections(
        diff,
        impact=impact,
        breaking_only=breaking_only,
        include_advisory=include_advisory,
        release=release,
        waivers=waivers,
        show_values=show_values,
        summary_only=summary_only,
    )
    if not sections:
        return "No semantic differences found."
    lines: list[str] = []
    for section in sections:
        lines.append(section.title)
        lines.extend(f"  {line}" for line in section.plain)
        for entry in section.entries:
            lines.append(f"  {entry.header}")
            lines.extend(f"    {detail}" for detail in entry.details)
        lines.append("")
    return "\n".join(lines).rstrip("\n")


#: The colour a console report gives a section's entries: breaking red, advisory amber.
#: Only the terminal view is coloured; ``console_text`` stays plain, so a written report and
#: a Markdown/HTML artifact keep the byte-identical text.
CONSOLE_COLOURS = {"Breaking changes": "red", "Advisory": "yellow"}


def console_markup(
    diff: SemanticDiff,
    *,
    impact: bool = False,
    breaking_only: bool = False,
    include_advisory: bool = True,
    release: ReleaseVerdict | None = None,
    waivers: WaiverOutcome | None = None,
    show_values: bool = False,
    summary_only: bool = False,
) -> str:
    """The console report with severity colour, as Rich markup.

    Same lines as :func:`console_text` — titles, indentation and wording — so the terminal
    view and the report written with ``--output`` never disagree about content.  Report text
    carries NodeIds and URIs, so every line is escaped before it becomes markup.
    """
    sections = _sections(
        diff,
        impact=impact,
        breaking_only=breaking_only,
        include_advisory=include_advisory,
        release=release,
        waivers=waivers,
        show_values=show_values,
        summary_only=summary_only,
    )
    if not sections:
        return "No semantic differences found."
    lines: list[str] = []
    for section in sections:
        lines.append(f"[bold]{escape(section.title)}[/]")
        colour = CONSOLE_COLOURS.get(section.title)
        for plain in section.plain:
            lines.append(f"  {escape(plain)}")
        for entry in section.entries:
            lines.append(_styled(f"  {entry.header}", colour))
            lines.extend(_styled(f"    {detail}", colour) for detail in entry.details)
        lines.append("")
    return "\n".join(lines).rstrip("\n")


def _styled(line: str, colour: str | None) -> str:
    """A report line in its severity colour, escaped so identifiers stay verbatim."""
    if colour is None:
        return escape(line)
    return f"[{colour}]{escape(line)}[/]"


def markdown_text(
    diff: SemanticDiff,
    *,
    impact: bool = False,
    breaking_only: bool = False,
    include_advisory: bool = True,
    release: ReleaseVerdict | None = None,
    waivers: WaiverOutcome | None = None,
    show_values: bool = False,
    summary_only: bool = False,
) -> str:
    """Markdown report, usable as a release note or PR comment."""
    sections = _sections(
        diff,
        impact=impact,
        breaking_only=breaking_only,
        include_advisory=include_advisory,
        release=release,
        waivers=waivers,
        show_values=show_values,
        summary_only=summary_only,
    )
    if not sections:
        return "No semantic differences found."
    lines = ["# Semantic diff", ""]
    if diff.old_source or diff.new_source:
        lines.append(f"- Old: `{diff.old_source}`")
        lines.append(f"- New: `{diff.new_source}`")
        lines.append("")
    breaking_count = len(diff.breaking) + len(diff.breaking_namespaces)
    if breaking_count:
        lines.append(
            f"> Release review: {breaking_count} breaking finding(s) require review before reuse."
        )
        lines.append("")
    for section in sections:
        lines.append(f"## {section.title}")
        for line in section.plain:
            lines.append(f"- {line}")
        for entry in section.entries:
            lines.append(f"- **{entry.header}**")
            lines.extend(f"  - {detail}" for detail in entry.details)
        lines.append("")
    return "\n".join(lines).rstrip("\n")


def html_text(
    diff: SemanticDiff,
    *,
    impact: bool = False,
    breaking_only: bool = False,
    include_advisory: bool = True,
    release: ReleaseVerdict | None = None,
    waivers: WaiverOutcome | None = None,
    show_values: bool = False,
    summary_only: bool = False,
) -> str:
    """Self-contained HTML report."""
    sections = _sections(
        diff,
        impact=impact,
        breaking_only=breaking_only,
        include_advisory=include_advisory,
        release=release,
        waivers=waivers,
        show_values=show_values,
        summary_only=summary_only,
    )
    title = "Semantic diff"
    if diff.old_source:
        title += f" of {html.escape(diff.old_source)}"
    parts = [
        "<!DOCTYPE html>",
        '<html lang="en"><head><meta charset="utf-8">',
        f"<title>{title}</title>",
        "<style>body{font-family:system-ui,sans-serif;max-width:60rem;margin:2rem auto}"
        "h2{margin:1.5rem 0 .5rem}ul{margin:.25rem 0}li{margin:.15rem 0}"
        ".detail{color:#555;font-family:ui-monospace,monospace;font-size:.9em}"
        ".breaking{color:#b3261e}.advisory{color:#8a6d3b}"
        "details{margin:.4rem 0}summary{cursor:pointer}</style></head><body>",
        "<h1>Semantic diff</h1>",
    ]
    if not sections:
        parts.append("<p>No semantic differences found.</p>")
    elif diff.old_source or diff.new_source:
        parts.append(
            f"<p>Old: <code>{html.escape(diff.old_source)}</code>"
            f" &nbsp; New: <code>{html.escape(diff.new_source)}</code></p>"
        )
    if len(sections) > 1:
        links = " | ".join(
            f'<a href="#{_anchor(section.title)}">{html.escape(section.title)}</a>'
            for section in sections
        )
        parts.append(f'<nav aria-label="Report sections">{links}</nav>')
    for section in sections:
        parts.append(f'<a id="{_anchor(section.title)}"></a>')
        parts.append(f"<h2>{html.escape(section.title)}</h2>")
        if section.plain:
            parts.append("<ul>")
            parts.extend(f"<li>{html.escape(line)}</li>" for line in section.plain)
            parts.append("</ul>")
        if section.entries:
            strong = _strong_for(section.title)
            groups = _namespace_groups(section.title, section.entries)
            if not groups:
                parts.append("<ul>")
                for entry in section.entries:
                    parts.extend(_entry_html(entry, strong))
                parts.append("</ul>")
            else:
                # A release spanning several namespaces is read namespace by namespace; the
                # blocks stay collapsed so the headline counts above stay the first thing a
                # reviewer sees.
                for uri, entries in groups:
                    count = len(entries)
                    plural = "node" if count == 1 else "nodes"
                    parts.append(
                        f"<details><summary>{html.escape(_namespace_label(uri))} "
                        f"({count} {plural})</summary>"
                    )
                    parts.append("<ul>")
                    for entry in entries:
                        parts.extend(_entry_html(entry, strong))
                    parts.append("</ul></details>")
    parts.append("</body></html>")
    return "\n".join(parts)


def _anchor(title: str) -> str:
    """A stable HTML id for a section title, e.g. ``Breaking changes`` -> ``breaking-changes``."""
    return re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")


#: Sections that describe nodes, and therefore can be grouped by namespace.
NODE_SECTION_TITLES = frozenset(
    {"Added nodes", "Removed nodes", "Modified nodes", "Renumbered nodes"}
)


def _namespace_groups(title: str, entries: tuple[Entry, ...]) -> list[tuple[str, list[Entry]]]:
    """Node entries bucketed by NamespaceUri, or empty when a section stays flat.

    Grouping happens only when several namespaces are involved — a one-namespace release is
    exactly as readable as the flat list it used to be.
    """
    if title not in NODE_SECTION_TITLES:
        return []
    grouped: dict[str, list[Entry]] = {}
    for entry in entries:
        grouped.setdefault(entry.namespace_uri, []).append(entry)
    if len(grouped) < 2:
        return []
    return [(uri, grouped[uri]) for uri in sorted(grouped)]


def _namespace_label(uri: str) -> str:
    """A namespace as a report names it: alias and URI, URI alone when there is no alias."""
    alias = alias_from_uri(uri) if uri else None
    return f"{alias} ({uri})" if alias else (uri or "unknown namespace")


def _entry_html(entry: Entry, strong: str) -> Iterator[str]:
    """One `<li>` block: the header plus its detail list."""
    yield f"<li>{strong}>{html.escape(entry.header)}</strong>"
    if entry.details:
        yield '<ul class="detail">'
        yield from (f"<li>{html.escape(detail)}</li>" for detail in entry.details)
        yield "</ul>"
    yield "</li>"


def _sections(
    diff: SemanticDiff,
    *,
    impact: bool,
    breaking_only: bool,
    include_advisory: bool,
    release: ReleaseVerdict | None = None,
    waivers: WaiverOutcome | None = None,
    show_values: bool = False,
    summary_only: bool = False,
) -> list[Section]:
    """Build the report structure shared by every format.

    ``breaking_only`` keeps the entries whose own severity is breaking — an identifier move
    stays visible even though it is reported apart from the other node sections.
    ``include_advisory`` is off when a caller asked for ``--no-advisory``.
    ``release`` puts the paper's release question at the top of the report (§3.3, §11.3).
    ``waivers`` adds the header block WP 15 requires: an acknowledgement of breaking changes
    and any waiver that was refused, so a reviewer sees what was accepted and on what terms.
    """
    # A report is not empty just because no *node* changed: a merge conflict or a namespace
    # finding is a fact a reader has to see.  Advisories hidden by --no-advisory do not count.
    if (
        diff.is_empty
        and not diff.namespaces
        and not diff.breaking
        and not (diff.advisory and include_advisory)
    ):
        if release is None and waivers is None:
            return []
        sections: list[Section] = []
        if waivers is not None and waivers.header_lines():
            sections.append(Section(title="Waivers", plain=waivers.header_lines()))
        if release is not None:
            sections.append(Section(title="Release verdict", plain=_release_lines(release)))
        return sections

    def kept(entries: list[EntryT]) -> list[EntryT]:
        return [
            entry
            for entry in entries
            if not breaking_only or entry.severity is Severity.BREAKING
        ]

    limit = diff.impact_limit
    sections = [
        Section(
            title="Summary",
            plain=_summary_lines(
                diff, impact=impact, include_advisory=include_advisory, release=release
            ),
        )
    ]
    if waivers is not None and waivers.header_lines():
        sections.append(Section(title="Waivers", plain=waivers.header_lines()))
    if release is not None:
        sections.append(Section(title="Release verdict", plain=_release_lines(release)))

    if summary_only:
        return sections

    if not breaking_only and diff.added:
        sections.append(
            Section(title="Added nodes", entries=tuple(_node_line(e, limit) for e in diff.added))
        )

    if diff.breaking:
        sections.append(
            Section(
                title="Breaking changes",
                entries=tuple(_breaking_line(entry) for entry in diff.breaking),
            )
        )
    elif breaking_only:
        sections.append(Section(title="Breaking changes", plain=("None",)))

    removed = kept(diff.removed)
    if removed:
        sections.append(
            Section(title="Removed nodes", entries=tuple(_node_line(e, limit) for e in removed))
        )

    modified = kept(diff.modified)
    if modified:
        sections.append(
            Section(
                title="Modified nodes",
                entries=tuple(
                    _modification_line(e, limit, show_values=show_values) for e in modified
                ),
            )
        )

    renumbered = kept(diff.renumbered)
    if renumbered:
        sections.append(
            Section(
                title="Renumbered nodes",
                entries=tuple(_renumbered_line(entry, limit) for entry in renumbered),
            )
        )

    namespace_entries = [
        entry for entry in diff.namespaces if not breaking_only or entry.breaking
    ]
    if namespace_entries:
        sections.append(
            Section(
                title="Namespace changes",
                entries=tuple(
                    _namespace_line(entry, include_advisory=include_advisory)
                    for entry in namespace_entries
                ),
            )
        )

    if impact and not breaking_only:
        total = total_impact(diff)
        if total:
            namespace_counts = _impact_namespace_counts(diff)
            namespace_summary = "impact namespaces: " + ", ".join(
                f"{alias} {count}" for alias, count in namespace_counts
            )
            sections.append(
                Section(
                    title="Impact",
                    plain=(_node_count(total), namespace_summary),
                )
            )

    if diff.advisory and include_advisory and not breaking_only:
        sections.append(
            Section(
                title="Advisory",
                plain=("Best practices to review; they do not block a release.",),
                entries=tuple(_breaking_line(entry) for entry in diff.advisory),
            )
        )
    return sections


def _summary_lines(
    diff: SemanticDiff,
    *,
    impact: bool,
    include_advisory: bool,
    release: ReleaseVerdict | None = None,
) -> tuple[str, ...]:
    lines = [
        _count_line("nodes", diff.old_nodes, diff.new_nodes),
        f"added: {len(diff.added)}   removed: {len(diff.removed)}   modified: {len(diff.modified)}",
    ]
    if diff.renumbered:
        lines.append(f"renumbered: {len(diff.renumbered)}")
    breaking_count = len(diff.breaking) + len(diff.breaking_namespaces)
    lines.append(f"breaking: {breaking_count}")
    if breaking_count:
        lines.append("release verdict: breaking changes require review")
    else:
        lines.append("release verdict: no breaking findings")
    advisory_namespaces = [
        entry for entry in diff.namespaces if entry.severity is Severity.ADVISORY
    ]
    if (diff.advisory or advisory_namespaces) and include_advisory:
        lines.append(f"advisory: {len(diff.advisory) + len(advisory_namespaces)}")
    if release is not None:
        lines.append(f"release: {release.recommendation}")
    waived = diff.waived_findings()
    if waived:
        lines.append(f"waived: {waived}")
    if impact:
        lines.append(_node_count(total_impact(diff)))
    return tuple(lines)


def _release_lines(release: ReleaseVerdict) -> tuple[str, ...]:
    """The release answer and the namespaces behind it, as report lines."""
    return tuple(release_text(release).splitlines())


def _strong_for(section_title: str) -> str:
    """The emphasis a section deserves: red for breaking, amber for advisory."""
    if section_title == "Breaking changes":
        return '<strong class="breaking">'
    if section_title == "Advisory":
        return '<strong class="advisory">'
    return "<strong>"


def _count_line(label: str, old: int, new: int) -> str:
    difference = new - old
    suffix = f" ({difference:+d})" if difference else ""
    return f"{label}: {old} {ARROW} {new}{suffix}"


def _node_header(entry: NodeEntry | NodeModification | RenumberedNode) -> str:
    """Where the change lives: name, node class, namespace alias and identifier."""
    return (
        f"{entry.label} [{entry.node_class}, ns={entry.namespace}, "
        f"{entry.node_id.identifier.as_xml()}]"
    )


def _impact_namespace_counts(diff: SemanticDiff) -> tuple[tuple[str, int], ...]:
    """Exact impacted-node counts grouped by NamespaceUri alias for the summary."""
    counts: dict[str, int] = {}
    identifiers: set[ExpandedNodeId] = set()
    for removed_entry in diff.removed:
        identifiers.update(removed_entry.impact_ids)
    for modified_entry in diff.modified:
        identifiers.update(modified_entry.impact_ids)
    for renumbered_entry in diff.renumbered:
        identifiers.update(renumbered_entry.impact_ids)
    for node_id in identifiers:
        namespace = getattr(node_id, "namespace", None) or ""
        alias_value = alias_from_uri(namespace) if namespace else None
        alias = alias_value or "unknown"
        counts[alias] = counts.get(alias, 0) + 1
    return tuple(sorted(counts.items()))


def _node_count(count: int, *, prefix: str = "total impact: ") -> str:
    """An impact count in one line, singular for one node."""
    return f"{prefix}{count} node" if count == 1 else f"{prefix}{count} nodes"


def _impact_details(
    impact: tuple[str, ...], *, count_only: bool = False, limit: int | None = None
) -> tuple[str, ...]:
    """Dependent nodes of a change; a long list is truncated, while the count stays exact."""
    if not impact:
        return ()
    if count_only:
        return (_node_count(len(impact), prefix="impact: "),)
    shown = [f"impact: {name}" for name in impact[:limit]]
    if limit is not None and len(impact) > limit:
        shown.append(f"... and {len(impact) - limit} more")
    return tuple(shown)


def _node_line(entry: NodeEntry, limit: int | None) -> Entry:
    return Entry(
        header=_node_header(entry),
        details=_impact_details(entry.impact, limit=limit),
        namespace_uri=entry.namespace_uri or entry.node_id.namespace,
    )


def _modification_line(
    entry: NodeModification, limit: int | None, *, show_values: bool = False
) -> Entry:
    details = tuple(
        change.describe()
        if show_values or change.kind != "value"
        else "Instance value changed (use --show-values for old/new XML)"
        for change in entry.changes
    )
    return Entry(
        header=_node_header(entry),
        details=details + _impact_details(entry.impact, count_only=True, limit=limit),
        namespace_uri=entry.namespace_uri or entry.node_id.namespace,
    )


def _renumbered_line(entry: RenumberedNode, limit: int | None) -> Entry:
    old = entry.old_node_id.identifier.as_xml()
    new = entry.new_node_id.identifier.as_xml()
    header = f"{entry.label} [{entry.node_class}, ns={entry.namespace}]: {old} {ARROW} {new}"
    details = tuple(change.describe() for change in entry.changes)
    if entry.confidence != "exact":
        details += (
            "Pairing inferred from namespace, BrowseName and node class; check it by hand.",
        )
    return Entry(
        header=header,
        details=details + _impact_details(entry.impact, count_only=True, limit=limit),
        namespace_uri=entry.namespace_uri or entry.node_id.namespace,
    )


def _namespace_line(entry: NamespaceChange, *, include_advisory: bool = True) -> Entry:
    """A namespace as a report shows it: totals, metadata deltas, and the rule it cites.

    The note is a *finding*, so `--no-advisory` leaves it out; totals and metadata deltas are
    facts a release note has to state, so they stay (§11.1, §11.3).
    """
    details = [
        _count_line("nodes", *entry.nodes),
        _count_line("references", *entry.references),
        _count_line("datatypes", *entry.datatypes),
    ]
    details.extend(delta.describe() for delta in entry.metadata)
    strongest = _strongest(entry.all_verdicts())
    if strongest is not None and strongest.severity is Severity.ADVISORY and not include_advisory:
        strongest = None
    if strongest is not None and strongest.severity is not Severity.INFO:
        note = f"{strongest.rule_id}: {strongest.rationale}"
        if strongest.waived:
            note = f"{note} [waived]"
        details.append(note)
    return Entry(header=f"{entry.alias} ({entry.uri})", details=tuple(details))


def _strongest(verdicts: list[RuleVerdict]) -> RuleVerdict | None:
    """The verdict a report cites: breaking first, then advisory, then information."""
    for severity in (Severity.BREAKING, Severity.ADVISORY, Severity.INFO):
        for candidate in verdicts:
            if candidate.severity is severity:
                return candidate
    return None


def _breaking_line(entry: BreakingChange) -> Entry:
    header = f"{entry.label} [{entry.node_id.identifier.as_xml()}]: {entry.reason}"
    details: list[str] = []
    if entry.rule_id is not None:
        details.append(f"{entry.rule_id}: {entry.rationale or ''}")
    if entry.affected is not None:
        details.append(_node_count(entry.affected, prefix="affects: "))
    if entry.waived:
        # WP 15: a waived or acknowledged finding stays in the report; only the gate skips it.
        details.append(f"waived: {entry.waived_by or 'by waiver'}")
    return Entry(header=header, details=tuple(details))
