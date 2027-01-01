"""Shared console rendering for every CLI command.

One grammar for all human-readable output: a section title at column 0, entries indented two
spaces, details indented four — the shape ``diff.render.console_text`` already writes.  A card
(``card``) wraps only the headline and the closing status, and only on an interactive terminal:
piped and CI output stays border-free, so a redirected report keeps being grep-able and a long
identifier or rationale is never cut at a box border.
"""

from __future__ import annotations

from collections.abc import Sequence

from rich.console import Console
from rich.markup import escape
from rich.panel import Panel

from nodeset_linker.diff.model import SemanticDiff
from nodeset_linker.diff.release import ReleaseVerdict
from nodeset_linker.diff.render import UNVALIDATED_NOTE, report_sections
from nodeset_linker.diff.waivers import WaiverOutcome

#: The single console every command renders through.
console = Console()

#: Severity colours: the palette a reviewer reads as breaking / advisory / information.
BREAKING = "red"
ADVISORY = "yellow"
INFO = "blue"
PASSED = "green"

#: The colour a console report gives a section's entries: breaking red, advisory amber.
#: Colouring is a terminal concern only; ``diff.render.console_text`` stays plain, so a written
#: report and a Markdown/HTML artifact keep the byte-identical text.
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

    Same lines as :func:`nodeset_linker.diff.render.console_text` — titles, indentation and
    wording — so the terminal view and the report written with ``--output`` never disagree
    about content.  Report text carries NodeIds and URIs, so every line is escaped before it
    becomes markup.  Rich lives only in this module: the library layers emit plain text and
    JSON, so importing them does not pull in a terminal dependency.
    """
    sections = report_sections(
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
        if diff.validated:
            return "No semantic differences found."
        return f"{escape(UNVALIDATED_NOTE)}\n\nNo semantic differences found."
    lines: list[str] = []
    if not diff.validated:
        lines.append(escape(UNVALIDATED_NOTE))
        lines.append("")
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


def is_tty() -> bool:
    """Whether a human is reading this output, rather than a pipe or a CI log."""
    return console.is_terminal


def card(title: str, lines: Sequence[str], *, border_style: str = PASSED) -> None:
    """The headline block: a card on a terminal, a plain title line otherwise."""
    if is_tty():
        console.print(Panel("\n".join(lines), title=title, border_style=border_style))
        return
    console.print(f"[bold]{escape(title)}[/]", soft_wrap=True)
    for line in lines:
        console.print(f"  {line}", soft_wrap=True)


def section(title: str, plain: Sequence[str] = ()) -> None:
    """A flat report block: a title at column 0, its lines indented two spaces."""
    console.print(f"[bold]{escape(title)}[/]", soft_wrap=True)
    for line in plain:
        console.print(f"  {line}", soft_wrap=True)


def findings(lines: Sequence[str], *, colour: str) -> None:
    """Finding text in its severity colour, escaped and never hard-wrapped."""
    for line in lines:
        console.print(f"  [{colour}]{escape(line)}[/]", soft_wrap=True)


def wrote(path: object) -> None:
    """One written artifact, verbatim: a wrapped filename is not a filename."""
    console.print(f"[green]wrote[/] {escape(str(path))}", soft_wrap=True)


def status(state: str) -> None:
    """The closing result line of every human-readable run — one sentinel to grep."""
    if state in {"FAILED", "BLOCKED"}:
        colour = BREAKING
    elif state == "PASSED":
        colour = PASSED
    else:
        colour = ADVISORY
    console.print(f"[bold {colour}]Status: {escape(state)}[/]")


def fail(message: str) -> None:
    """A failure headline; paths stay intact, so nothing is word-wrapped."""
    console.print(f"[bold red]error:[/] {message}", soft_wrap=True)
