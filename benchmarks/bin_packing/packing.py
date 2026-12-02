"""Online bin packing driven by a `priority` function, and its scoring.

The priority function works in units of the bin capacity, so every family
looks the same to it:

    priority(item, bins) -> scores
      item: size of the arriving item, as a fraction of capacity (0, 1]
      bins: remaining space of every open bin that can fit the item, in the
            order the bins were opened, followed by one fresh empty bin
            (always 1.0, i.e. "open a new bin")
      scores: one number per entry of `bins`; the item goes to the highest

Feasibility is checked here with integer sizes, so the priority function
cannot overfill a bin; it can only choose among bins that fit.
"""

from typing import Callable

import numpy as np

from instances import FAMILIES, Instance

Priority = Callable[[float, np.ndarray], np.ndarray]


class InvalidPriority(Exception):
    """The priority function returned something unusable."""


def pack_online(priority: Priority, inst: Instance) -> int:
    """Pack the items one by one in arrival order; return the bins used."""
    capacity = inst.capacity
    remaining = np.zeros(len(inst.items), dtype=np.int64)  # space left per open bin
    n_open = 0
    for item in inst.items:
        fits = np.nonzero(remaining[:n_open] >= item)[0]
        bins = np.append(remaining[fits], capacity) / capacity
        scores = np.asarray(priority(item / capacity, bins), dtype=float)
        if scores.shape != bins.shape or not np.all(np.isfinite(scores)):
            raise InvalidPriority(
                f"priority returned shape {scores.shape} (expected {bins.shape}) "
                "or non-finite values"
            )
        choice = int(np.argmax(scores))  # ties go to the earliest bin
        if choice == len(fits):  # the fresh empty bin
            remaining[n_open] = capacity - item
            n_open += 1
        else:
            remaining[fits[choice]] -= item
    return n_open


def lower_bound(inst: Instance) -> int:
    """No packing can use fewer bins than ceil(total size / capacity)."""
    return int(-(-int(inst.items.sum()) // inst.capacity))


def score_instances(priority: Priority, instances: list[Instance]) -> dict[str, float]:
    """Per-family quality (mean of lower_bound / bins_used, 1.0 = perfect)
    and per-family excess bins over the lower bound, in %."""
    quality: dict[str, list[float]] = {f: [] for f in FAMILIES}
    excess: dict[str, list[float]] = {f: [] for f in FAMILIES}
    for inst in instances:
        used, lb = pack_online(priority, inst), lower_bound(inst)
        quality[inst.family].append(lb / used)
        excess[inst.family].append(100.0 * (used - lb) / lb)
    metrics = {f: float(np.mean(quality[f])) for f in FAMILIES}
    metrics |= {f"{f}_excess_pct": float(np.mean(excess[f])) for f in FAMILIES}
    metrics["combined_score"] = float(np.mean([metrics[f] for f in FAMILIES]))
    return metrics
