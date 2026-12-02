# EVOLVE-BLOCK-START
"""Priority function for online bin packing (Best Fit)."""

import numpy as np


def priority(item: float, bins: np.ndarray) -> np.ndarray:
    """Score every candidate bin for the arriving item; the highest wins.

    Uses the Best Fit rule: place the item into the open bin with the least
    remaining space that can accommodate it (tightest fit). This minimizes the
    leftover space in the chosen bin and tends to reduce overall waste.

    Args:
        item: size of the arriving item, as a fraction of bin capacity.
        bins: remaining space of each open bin that can fit the item, in the
            order the bins were opened, followed by one fresh empty bin
            (value 1.0). Every entry is >= item.

    Returns:
        One score per entry of `bins` (same shape, finite values).
    """
    # Score = item - remaining, so the highest score corresponds to the smallest
    # remaining that fits (i.e., the tightest fit). Fresh bin (remaining=1.0) gets
    # the lowest score and is only used if no open bin fits better.
    return item - bins
# EVOLVE-BLOCK-END
