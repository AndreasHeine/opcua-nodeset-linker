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

#: The single console every command renders through.
console = Console()

#: Severity colours: the palette a reviewer reads as breaking / advisory / information.
BREAKING = "red"
ADVISORY = "yellow"
INFO = "blue"
PASSED = "green"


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
