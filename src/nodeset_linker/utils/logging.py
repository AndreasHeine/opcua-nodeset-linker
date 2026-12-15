"""Structured logging for the library layers.

The library is silent by default: ``nodeset_linker``'s logger carries a ``NullHandler``, so a
service that imports the diff API does not get terminal noise and a caller decides where records
go.  ``configure()`` opts in — a stderr handler for a human, or nothing at all for a CI wrapper
that reads the JSON instead.  Rich stays in the CLI: library layers write plain text records and
machine-readable failure records, never console markup.

A failure record is the machine-readable twin of a CLI failure line.  A CI consumer should not
have to parse prose to learn *why* a run failed, so every failure carries a kind, the rule id and
severity behind it when there is one, and the exit code the process returns.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from typing import Any

#: The logger every library layer logs through.  Namespaced by package, so a host application
#: can raise or lower it without touching third-party loggers.
LOGGER = logging.getLogger("nodeset_linker")

#: Silent unless a caller configures a handler: importing the library must not print anything.
LOGGER.addHandler(logging.NullHandler())

#: The failure kinds a run can end with.  Stable user-facing vocabulary: a CI wrapper switches on
#: these, not on the prose.  ``gate`` is the release-review answer, the others are input faults.
FAILURE_KINDS = frozenset({"usage", "parse", "validation", "export", "waiver", "gate"})

#: Exit codes the CLI returns.  v1 keeps every gate at 1; ``--exit-codes-v2`` distinguishes the
#: gate that fired (2 usage, 3 breaking, 4 advisory, 5 release verdict).
EXIT_FAILURE = 1
EXIT_USAGE_V2 = 2
EXIT_BREAKING_V2 = 3
EXIT_ADVISORY_V2 = 4
EXIT_RELEASE_V2 = 5


@dataclass(frozen=True, slots=True)
class FailureRecord:
    """One failure as a consumer can read it: kind, rule, severity, exit code, message."""

    kind: str
    message: str
    exit_code: int
    #: The rule the failure came from, e.g. ``BP-Declaration-Removed``.
    rule_id: str | None = None
    #: ``breaking`` / ``advisory`` / ``info`` when the failure reports a finding.
    severity: str | None = None
    #: Which gate fired for a ``gate`` failure: ``breaking`` / ``advisory`` / ``release``.
    gate: str | None = None

    def as_json(self) -> dict[str, Any]:
        """Keys in a fixed order; absent fields are omitted rather than null."""
        payload: dict[str, Any] = {
            "kind": self.kind,
            "message": self.message,
            "exit_code": self.exit_code,
        }
        if self.rule_id is not None:
            payload["rule_id"] = self.rule_id
        if self.severity is not None:
            payload["severity"] = self.severity
        if self.gate is not None:
            payload["gate"] = self.gate
        return payload


def failure_record(
    kind: str,
    message: str,
    *,
    exit_code: int = EXIT_FAILURE,
    rule_id: str | None = None,
    severity: str | None = None,
    gate: str | None = None,
) -> FailureRecord:
    """Record a failure on the library logger and hand back its structured form."""
    LOGGER.error("%s: %s", kind, message)
    return FailureRecord(
        kind=kind,
        message=message,
        exit_code=exit_code,
        rule_id=rule_id,
        severity=severity,
        gate=gate,
    )


def failure_json(record: FailureRecord) -> str:
    """The failure record as one JSON line — the shape ``--json`` writes to stderr."""
    return json.dumps(record.as_json(), ensure_ascii=False)


def configure(*, verbose: bool = False, level: int | None = None) -> logging.Logger:
    """Opt in to log output on stderr.

    Nothing here is required: the logger stays silent until a caller asks.  ``verbose`` shows the
    detail a reviewer wants (drops, omissions, conflicts); ``level`` overrides it for an
    application that owns its own handlers.  ``reset_logging()`` puts the silence back.
    """
    resolved = level if level is not None else (logging.DEBUG if verbose else logging.INFO)
    LOGGER.setLevel(resolved)
    if not any(isinstance(handler, logging.StreamHandler) for handler in LOGGER.handlers):
        handler = logging.StreamHandler()
        handler.setLevel(resolved)
        handler.setFormatter(logging.Formatter("%(levelname)s %(name)s: %(message)s"))
        LOGGER.addHandler(handler)
    return LOGGER


def reset_logging() -> logging.Logger:
    """Back to the silent default: only the ``NullHandler`` remains."""
    for handler in LOGGER.handlers:
        if isinstance(handler, logging.StreamHandler):
            LOGGER.removeHandler(handler)
    LOGGER.setLevel(logging.NOTSET)
    return LOGGER
