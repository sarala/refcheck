"""Print a before/after table for two eval runs (markdown, for PR descriptions).

uv run python -m refcheck.eval.compare eval/runs/<base> eval/runs/<head>
"""

import argparse
import json
from pathlib import Path
from typing import Any

# Metrics where a lower value is better; everything else numeric is higher-is-better
# except plain counts, which are shown without a verdict.
LOWER_IS_BETTER = (
    "wrong",
    "missed",
    "ece",
    "seconds",
    "cost",
    "searches",
    "api_calls",
    "api_errors",
    "failed",
    "false_positive",
    "per_control",
)
HIGHER_IS_BETTER = ("precision", "recall", "f1", "accuracy", "correct", "cache_hit_rate")


def _load(path: Path) -> dict[str, Any]:
    file = path / "results.json" if path.is_dir() else path
    data: dict[str, Any] = json.loads(file.read_text())
    return data


def _verdict(metric: str, delta: float) -> str:
    if delta == 0:
        return ""
    if any(k in metric for k in HIGHER_IS_BETTER):
        return "better" if delta > 0 else "worse"
    if any(k in metric for k in LOWER_IS_BETTER):
        return "better" if delta < 0 else "worse"
    return ""


def _fmt(value: Any) -> str:
    if value is None:
        return "n/a"
    if isinstance(value, float):
        return f"{value:.4g}"
    return str(value)


def compare(base: dict[str, Any], head: dict[str, Any]) -> str:
    notes = []
    for key in ("set", "split", "parser"):
        if base.get(key) != head.get(key):
            notes.append(f"Warning: {key} differs ({base.get(key)} vs {head.get(key)}).")
    lines = [
        f"Base `{base['run_id']}` vs head `{head['run_id']}`",
        "",
        *notes,
        "| Metric | Before | After | Change | |",
        "|---|---|---|---|---|",
    ]
    b_metrics, h_metrics = base["metrics"], head["metrics"]
    for metric in list(dict.fromkeys([*b_metrics, *h_metrics])):
        b, h = b_metrics.get(metric), h_metrics.get(metric)
        change, verdict = "", ""
        if isinstance(b, int | float) and isinstance(h, int | float):
            delta = h - b
            change = f"{delta:+.4g}" if delta else "0"
            verdict = _verdict(metric, delta)
        lines.append(f"| {metric} | {_fmt(b)} | {_fmt(h)} | {change} | {verdict} |")
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base", type=Path)
    parser.add_argument("head", type=Path)
    args = parser.parse_args()
    print(compare(_load(args.base), _load(args.head)))


if __name__ == "__main__":
    main()
