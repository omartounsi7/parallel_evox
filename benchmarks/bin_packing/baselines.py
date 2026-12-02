"""Score classic reference rules on the suite, to know the floor and ceiling.

Online rules (same setting as the evolved program):
  First Fit  - earliest opened bin that fits (the starting program)
  Best Fit   - the bin left with the least space after packing
  Worst Fit  - the open bin left with the most space after packing
Offline rule (sees all items first, so not reachable online; a rough ceiling):
  First Fit Decreasing - sort items largest first, then First Fit

Usage: .venv/bin/python benchmarks/bin_packing/baselines.py
"""

import dataclasses
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from instances import FAMILIES, load_instances  # noqa: E402
from packing import score_instances  # noqa: E402


def first_fit(item, bins):
    return -np.arange(len(bins), dtype=float)


def best_fit(item, bins):
    return -(bins - item)


def worst_fit(item, bins):
    scores = bins - item
    scores[-1] = -1.0  # open a new bin only when no open bin fits
    return scores


def sorted_decreasing(instances):
    return [dataclasses.replace(i, items=np.sort(i.items)[::-1]) for i in instances]


def main() -> None:
    for split in ("train", "heldout"):
        instances = load_instances(split)
        rows = {
            "First Fit": score_instances(first_fit, instances),
            "Best Fit": score_instances(best_fit, instances),
            "Worst Fit": score_instances(worst_fit, instances),
            "FFD (offline)": score_instances(first_fit, sorted_decreasing(instances)),
        }
        print(f"\n== {split}: quality = lower_bound / bins_used (excess bins %)")
        print(f"{'rule':<15}{'combined':>10}" + "".join(f"{f:>18}" for f in FAMILIES))
        for name, m in rows.items():
            cells = "".join(f"{m[f]:>10.4f} ({m[f + '_excess_pct']:>4.1f}%)" for f in FAMILIES)
            print(f"{name:<15}{m['combined_score']:>10.4f}{cells}")


if __name__ == "__main__":
    main()
