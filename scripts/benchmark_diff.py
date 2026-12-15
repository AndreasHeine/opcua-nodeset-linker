"""Measure semantic diff stages on user-supplied NodeSet files or bundles.

``--budget SECONDS`` turns the measurement into a regression guard: the run fails with exit code 1
when the wall clock of the whole pipeline exceeds the budget, so CI reports a slowdown instead of
printing numbers nobody compares.  ``--json`` writes one machine-readable summary line, which is
what the CI job uploads as an artifact.
"""

from __future__ import annotations

import argparse
import json
import sys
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
    parser.add_argument(
        "--budget",
        type=float,
        default=None,
        help="fail with exit code 1 when the total wall clock exceeds this many seconds",
    )
    parser.add_argument(
        "--json", action="store_true", help="print one machine-readable JSON summary line"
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

    total = old_load + new_load + context_load + compare_time + impact_time + render_time
    summary = {
        "old_nodes": old_model.node_count(),
        "new_nodes": new_model.node_count(),
        "contexts": len(context_models),
        "added": len(result.added),
        "removed": len(result.removed),
        "modified": len(result.modified),
        "renumbered": len(result.renumbered),
        "seconds": {
            "load_old": old_load,
            "load_new": new_load,
            "load_context": context_load,
            "compare": compare_time,
            "impact": impact_time,
            "render": render_time,
            "total": total,
        },
        "rendered_chars": len(rendered),
        "budget": args.budget,
        "within_budget": args.budget is None or total <= args.budget,
    }

    if args.json:
        print(json.dumps(summary))
    else:
        print(f"old: {summary['old_nodes']} nodes, load {old_load:.3f}s")
        print(f"new: {summary['new_nodes']} nodes, load {new_load:.3f}s")
        print(f"contexts: {summary['contexts']}, combined load {context_load:.3f}s")
        print(
            f"changes: {summary['added']} added, {summary['removed']} removed, "
            f"{summary['modified']} modified, {summary['renumbered']} renumbered"
        )
        print(f"compare: {compare_time:.3f}s")
        print(f"impact: {impact_time:.3f}s")
        print(f"render: {render_time:.3f}s ({summary['rendered_chars']} characters)")
        print(f"total: {total:.3f}s")
        if args.budget is not None:
            status = "within" if summary["within_budget"] else "OVER"
            print(f"budget: {args.budget:.3f}s ({status})")

    if not summary["within_budget"]:
        assert args.budget is not None
        print(
            f"benchmark over budget: {total:.3f}s > {args.budget:.3f}s", file=sys.stderr
        )
        raise SystemExit(1)


if __name__ == "__main__":
    main()
