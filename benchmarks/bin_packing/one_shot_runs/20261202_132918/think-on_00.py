# EVOLVE-BLOCK-START
"""Priority function for online bin packing (Best Fit)."""

import numpy as np


def priority(item: float, bins: np.ndarray) -> np.ndarray:
    """Score every candidate bin for the arriving item; the highest wins.

    Uses Best Fit: place the item into the open bin with the smallest
    remaining capacity that can hold it (tightest fit). This minimizes the
    leftover space in the chosen bin and tends to reduce fragmentation.

    Args:
        item: size of the arriving item, as a fraction of bin capacity.
        bins: remaining space of each open bin that can fit the item, in the
            order the bins were opened, followed by one fresh empty bin
            (value 1.0). Every entry is >= item.

    Returns:
        One score per entry of `bins` (same shape, finite values).
    """
    residuals = np.asarray(bins, dtype=float)
    scores = item - residuals
    scores[residuals < item] = -1e9
    return scores

# EVOLVE-BLOCK-END
