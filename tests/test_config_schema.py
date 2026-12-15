"""Freshness of the config schema the Web UI builds its form from."""

from __future__ import annotations

import json
from pathlib import Path

from nodeset_linker.app import config_json_schema
from nodeset_linker.config import LinkerConfig
from nodeset_linker.config.schema import parse_config_text
from nodeset_linker.utils.errors import ParseError

REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
SCHEMA_FILE = REPOSITORY_ROOT / "web" / "src" / "config" / "schema.json"


class TestSchemaFreshness:
    def test_committed_schema_matches_the_model(self) -> None:
        # The UI imports this file; a stale copy would offer keys the engine refuses.
        text = SCHEMA_FILE.read_text(encoding="utf-8")
        assert text == json.dumps(config_json_schema(), indent=2, sort_keys=True) + "\n"

    def test_schema_lists_every_config_field(self) -> None:
        schema = config_json_schema()
        assert set(schema["properties"]) == set(LinkerConfig.model_fields)

    def test_required_keys_are_the_ones_yaml_must_supply(self) -> None:
        schema = config_json_schema()
        assert schema["required"] == ["nodesets", "roots"]

    def test_unknown_keys_are_refused_by_the_schema(self) -> None:
        assert config_json_schema()["additionalProperties"] is False


class TestParseConfigText:
    def test_yaml_and_json_text_are_accepted(self) -> None:
        yaml = "nodesets: [a.xml]\nroots: [browseName=X]\nmode: STRICT\n"
        json_text = '{"nodesets": ["a.xml"], "roots": ["browseName=X"], "mode": "STRICT"}'
        assert parse_config_text(yaml).mode == "STRICT"
        assert parse_config_text(json_text).mode == "STRICT"

    def test_unknown_key_names_the_yaml_spelling(self) -> None:
        message = _refusal("nodesets: [a.xml]\nroots: [browseName=X]\nno_such_key: 1\n")
        assert "unknown key 'no_such_key'" in message

    def test_bad_mode_names_the_values_a_user_can_type(self) -> None:
        message = _refusal("nodesets: [a.xml]\nroots: [browseName=X]\nmode: TORQUE\n")
        assert "STRICT" in message and "OPTIONAL_AWARE" in message

    def test_origin_is_named_in_the_message(self) -> None:
        message = _refusal("nodesets: []\nroots: [browseName=X]\n", origin="wizard config")
        assert "wizard config" in message

    def test_empty_text_is_refused(self) -> None:
        assert "expected a YAML mapping" in _refusal("")


def _refusal(text: str, origin: str = "config") -> str:
    try:
        parse_config_text(text, origin=origin)
    except ParseError as error:
        return str(error)
    raise AssertionError("expected a refusal")
