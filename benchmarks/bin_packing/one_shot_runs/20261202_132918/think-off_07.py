# EVOLVE-BLOCK-START
"""Priority function for online bin packing."""

import numpy as np


def priority(item: float, bins: np.ndarray) -> np.ndarray:
    """Score every candidate bin for the arriving item; the highest wins.

    Uses Best Fit: prefer the bin with the smallest remaining space that still
    fits the item (i.e., the tightest fit). This minimizes leftover waste and
    reduces fragmentation compared to First Fit.

    Args:
        item: size of the arriving item, as a fraction of bin capacity.
        bins: remaining space of each open bin that can fit the item, in the
            order the bins were opened, followed by one fresh empty bin
            (value 1.0). Every entry is >= item.

    Returns:
        One score per entry of `bins` (same shape, finite values). The item is
        placed in the entry with the highest score (ties go to the earliest).
    """
    # Best Fit score: higher is better, so use negative absolute difference.
    # The bin with remaining space closest to the item size gets the highest score.
    scores = -np.abs(bins - item)
    return scores

# EVOLVE-BLOCK-END
