# EVOLVE-BLOCK-START
"""Priority function for online bin packing."""

import numpy as np


def priority(item: float, bins: np.ndarray) -> np.ndarray:
    """Score every candidate bin for the arriving item; the highest wins.

    Uses a Best Fit style priority: the arriving item is placed into the open
    bin with the smallest remaining space that still fits it, i.e. the bin that
    leaves the smallest leftover after the placement.  This minimises the wasted
    space of the current placement and is a strict improvement over the previous
    First Fit behaviour (which always used the earliest opened bin).

    Args:
        item: size of the arriving item, as a fraction of bin capacity.
        bins: remaining space of each open bin that can fit the item, in the
            order the bins were opened, followed by one fresh empty bin
            (value 1.0). Every entry is >= item.

    Returns:
        One score per entry of `bins` (same shape, finite values).
    """
    # leftover space after putting the item into each candidate bin
    leftover = bins - item
    # highest score == smallest leftover == tightest fit
    # (argmax picks the earliest entry on ties, as required)
    return -leftover

# EVOLVE-BLOCK-END
