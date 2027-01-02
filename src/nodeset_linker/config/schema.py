"""Configuration: YAML input validated with Pydantic."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlsplit

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from pydantic import ValidationError as PydanticValidationError

from nodeset_linker.models.node_class import ModellingRule
from nodeset_linker.retention.engine import CustomRule
from nodeset_linker.utils.errors import ParseError

Mode = Literal["STRICT", "OPTIONAL_AWARE", "RUNTIME", "CUSTOM"]


class CustomRulesConfig(BaseModel):
    """``retain:`` / ``exclude:`` sections of a custom policy."""

    model_config = ConfigDict(extra="forbid")

    retain: list[str] = Field(default_factory=list)
    exclude: list[str] = Field(default_factory=list)


class ExportConfig(BaseModel):
    """Choose one serialization strategy without changing retention."""

    model_config = ConfigDict(extra="forbid")

    mode: Literal["merged", "split"] = "merged"
    file: str | None = Field(default=None, min_length=1)
    directory: str | None = Field(default=None, min_length=1)

    @model_validator(mode="after")
    def _destination_matches_mode(self) -> ExportConfig:
        if self.mode == "merged":
            if self.directory is not None:
                raise ValueError("merged export uses file, not directory")
            if self.file is None:
                self.file = "out/reduced.xml"
        else:
            if self.file is not None:
                raise ValueError("split export uses directory, not file")
            if self.directory is None:
                self.directory = "out"
        return self


class LinkerConfig(BaseModel):
    """Top-level configuration of one linking run."""

    # A typo'd key must fail the load, not silently configure nothing: an unknown key
    # here (``ouput:``) would run with defaults and quietly write the wrong file.
    model_config = ConfigDict(extra="forbid")

    nodesets: list[str] = Field(min_length=1)
    mode: Mode = "STRICT"
    roots: list[str] = Field(min_length=1)
    output: str | None = Field(default=None, min_length=1)
    export: ExportConfig | None = None
    custom: CustomRulesConfig | None = None
    validate_before_export: bool = True
    mark_namespace_subsets: bool = True
    """Write ``IsNamespaceSubset=true`` for namespaces the reduction cut down.

    The flag lives on the namespace metadata object (OPC 10000-5), not in the file
    header; turning this off leaves whatever value the source document had in place.
    """

    external: list[str] = Field(default_factory=list)
    """ModelUris / namespace URIs whose node declarations are left out of the output.

    This is *not* a reduction.  The nodes of an externalized model are omitted even when
    the dependency closure pulled them in, while every reference that points at them is
    kept and the namespace URI stays in ``NamespaceUris``.  A dependency is configured by
    the stable ModelUri / namespace URI — never by a document-local namespace index — and
    the OPC UA namespace (``http://opcfoundation.org/UA/``) may be externalized like any
    other model.  Declaring a dependency does not free the consumer from it: the
    application importing the file has to make the required model available.
    """

    @model_validator(mode="after")
    def _one_export_configuration(self) -> LinkerConfig:
        if self.output is not None and self.export is not None:
            raise ValueError("configure either output or export, not both")
        return self

    @field_validator("external")
    @classmethod
    def _external_are_model_uris(cls, value: list[str]) -> list[str]:
        """Only URIs count as dependencies; identifiers and indexes do not.

        The URI is stored in its canonical spelling: OPC 10000-5 writes a namespace URI with a
        trailing ``/``, so ``http://opcfoundation.org/UA/DI`` and ``http://opcfoundation.org/UA/DI/``
        mean the same model.  Normalising here is what makes a dependency actually match the
        namespace a document declares — a spelling that matches nothing would silently externalize
        nothing.
        """
        uris: list[str] = []
        for entry in value:
            stripped = entry.strip()
            if not stripped:
                raise ValueError(
                    "external dependency must be a ModelUri / namespace URI, not empty"
                )
            if stripped.lower().startswith(("ns=", "nsu=", "i=", "s=", "g=", "b=", "index:")):
                raise ValueError(
                    f"external dependency {stripped!r} is a namespace index or identifier, "
                    "which only means something inside one document; configure the ModelUri / "
                    "namespace URI instead (e.g. http://opcfoundation.org/UA/DI/)"
                )
            try:
                parsed = urlsplit(stripped)
            except ValueError as exc:
                raise ValueError(
                    f"external dependency {stripped!r} is not a valid namespace URI"
                ) from exc
            if not parsed.scheme or (
                parsed.scheme.lower() in {"http", "https"} and not parsed.netloc
            ):
                raise ValueError(
                    f"external dependency {stripped!r} is not a namespace URI "
                    "(e.g. http://opcfoundation.org/UA/DI/ or urn:example:model)"
                )
            canonical = stripped
            if parsed.scheme.lower() in {"http", "https"} and not canonical.endswith("/"):
                canonical += "/"
            uris.append(canonical)
        return list(dict.fromkeys(uris))

    def custom_rules(self) -> list[CustomRule]:
        """Translate the YAML rules into retention rules (retain wins over exclude)."""
        if self.custom is None:
            return []
        rules = [CustomRule(include=True, **_parse_rule(line)) for line in self.custom.retain]
        rules += [CustomRule(include=False, **_parse_rule(line)) for line in self.custom.exclude]
        return rules


def parse_config_text(text: str, *, origin: str = "config") -> LinkerConfig:
    """Schema-validate configuration text (YAML) — what an embedder with a form, not a file, needs.

    The error shaping is shared with :func:`load_config`, so a UI that sends the same text a YAML
    file would carry gets the same refusal and the same key names.
    """
    try:
        raw = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise ParseError(f"{origin}: {exc}") from exc
    if not isinstance(raw, dict):
        raise ParseError(f"{origin}: expected a YAML mapping")
    return _validate_config(raw, origin)


def load_config(path: Path | str) -> LinkerConfig:
    """Read and schema-validate a YAML configuration file."""
    try:
        raw = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise ParseError(f"{path}: {exc}") from exc
    if not isinstance(raw, dict):
        raise ParseError(f"{path}: expected a YAML mapping")
    return _validate_config(raw, str(path))


def _validate_config(raw: dict[str, Any], origin: str) -> LinkerConfig:
    """Turn a mapping into a :class:`LinkerConfig`, naming the spellings a user typed."""
    try:
        return LinkerConfig.model_validate(raw)
    except PydanticValidationError as exc:
        lines = [f"{origin}: invalid configuration"]
        for error in exc.errors(include_url=False):
            location = ".".join(str(part) for part in error["loc"])
            message = str(error["msg"])
            if error["type"] == "extra_forbidden":
                message = f"unknown key '{location}'"
            elif error["type"] == "literal_error":
                allowed = error.get("ctx", {}).get("expected")
                message = f"invalid value; expected {allowed}" if allowed else message
            lines.append(f"  {location}: {message}")
        raise ParseError("\n".join(lines)) from exc


#: Custom rule keywords, lower-cased, mapped to the ``CustomRule`` fields they fill.
RULE_KEYS: dict[str, str] = {
    "namespace": "namespace",
    "browsename": "browse_name",
    "nodeclass": "node_class",
    "modellingrule": "modelling_rule",
}

#: How each keyword is spelled in YAML — error messages must name the keys a user
# *types*, not the dataclass fields the parser fills.
RULE_KEY_SPELLINGS: dict[str, str] = {
    "namespace": "namespace",
    "browsename": "browseName",
    "nodeclass": "nodeClass",
    "modellingrule": "modellingRule",
}


#: Exact spellings accepted for ``modellingRule``, derived from the enum so the
#: accepted list can never drift from the model; ``NO_RULE`` spells as ``None``.
_MODELLING_SPELLINGS = {str(rule.value) for rule in ModellingRule}


def _parse_rule(line: str) -> dict[str, str | None]:
    """``namespace=<uri glob>`` / ``browseName=*Diagnostics*`` → keyword arguments."""
    key, sep, value = line.partition("=")
    if not sep or not value:
        raise ParseError(f"invalid custom rule: {line!r} (expected key=value)")
    lowered = key.lower()
    if lowered not in RULE_KEYS:
        raise ParseError(
            f"invalid custom rule: {line!r} (supported keys: "
            f"{', '.join(sorted(RULE_KEY_SPELLINGS.values()))}; values may contain globs)"
        )
    if lowered == "modellingrule" and value.lower() not in {
        spelling.lower() for spelling in _MODELLING_SPELLINGS
    }:
        raise ParseError(
            f"invalid custom rule: {line!r} (modellingRule must be one of "
            f"{', '.join(sorted(_MODELLING_SPELLINGS))}, case-insensitive; globs are "
            "not supported here)"
        )
    return {field: value if lowered == alias else None for alias, field in RULE_KEYS.items()}
