"""Measure semantic diff stages on user-supplied NodeSet files or bundles."""

from __future__ import annotations

import argparse
from pathlib import Path
from time import perf_counter

from nodeset_linker.diff import apply_impact, diff_models, markdown_text
from nodeset_linker.repository.bundle import bundle_files
from nodeset_linker.repository.model import SemanticModel, load_nodesets


def _load(path: Path, label: str) -> tuple[SemanticModel, float]:
    start = perf_counter()
    model = load_nodesets(bundle_files(path, label), tolerate_duplicates=True)
    return model, perf_counter() - start


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("old", type=Path, help="old NodeSet or split bundle")
    parser.add_argument("new", type=Path, help="new NodeSet or split bundle")
    parser.add_argument(
        "--context", type=Path, action="append", default=[], help="consumer model; repeatable"
    )
    args = parser.parse_args()

    old_model, old_load = _load(args.old, "old")
    new_model, new_load = _load(args.new, "new")
    context_models: list[SemanticModel] = []
    context_load = 0.0
    for path in args.context:
        model, elapsed = _load(path, "context")
        context_models.append(model)
        context_load += elapsed

    started = perf_counter()
    result = diff_models(old_model, new_model, old_source=str(args.old), new_source=str(args.new))
    compare_time = perf_counter() - started

    started = perf_counter()
    apply_impact(result, old_model, new_model, context=context_models)
    impact_time = perf_counter() - started

    started = perf_counter()
    rendered = markdown_text(result, impact=True)
    render_time = perf_counter() - started

    print(f"old: {old_model.node_count()} nodes, load {old_load:.3f}s")
    print(f"new: {new_model.node_count()} nodes, load {new_load:.3f}s")
    print(f"contexts: {len(context_models)}, combined load {context_load:.3f}s")
    print(
        f"changes: {len(result.added)} added, {len(result.removed)} removed, "
        f"{len(result.modified)} modified, {len(result.renumbered)} renumbered"
    )
    print(f"compare: {compare_time:.3f}s")
    print(f"impact: {impact_time:.3f}s")
    print(f"render: {render_time:.3f}s ({len(rendered)} characters)")
    total = old_load + new_load + context_load + compare_time + impact_time + render_time
    print(f"total: {total:.3f}s")


if __name__ == "__main__":
    main()
