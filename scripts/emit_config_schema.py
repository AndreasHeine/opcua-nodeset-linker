"""Generate the JSON Schema the Web UI builds its config form from.

The schema comes from ``LinkerConfig`` itself, so the form cannot invent semantics or drift
from validation (``extra="forbid"``, rule spellings).  The committed file is checked for
freshness by ``tests/test_config_schema.py``, the same way the demo reports are.

Usage::

    .venv\\Scripts\\python.exe scripts/emit_config_schema.py [--output web/src/config/schema.json]
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUTPUT = REPOSITORY_ROOT / "web" / "src" / "config" / "schema.json"


def schema_payload() -> dict[str, Any]:
    """The JSON Schema of ``LinkerConfig``, with the rule spellings the model accepts."""
    from nodeset_linker.app.api import config_json_schema

    return config_json_schema()


def write_schema(output: Path) -> Path:
    """Write the schema deterministically so a byte-for-byte freshness check is meaningful."""
    text = json.dumps(schema_payload(), indent=2, sort_keys=True) + "\n"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(text, encoding="utf-8")
    return output


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Emit the LinkerConfig JSON Schema for the Web UI."
    )
    parser.add_argument("--output", default=str(DEFAULT_OUTPUT))
    args = parser.parse_args()
    path = write_schema(Path(args.output))
    print(f"wrote {path}")


if __name__ == "__main__":
    main()
