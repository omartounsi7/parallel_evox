# EVOLVE-BLOCK-START
"""Priority function for online bin packing (Best Fit)."""

import numpy as np


def priority(item: float, bins: np.ndarray) -> np.ndarray:
    """Score every candidate bin for the arriving item; the highest wins.

    Uses a Best Fit style score: the item is assigned to the bin with the least
    remaining space that can still fit it, i.e. the bin whose post-placement
    residual is smallest.

    Args:
        item: size of the arriving item, as a fraction of bin capacity.
        bins: remaining space of each open bin that can fit the item, in the
            order the bins were opened, followed by one fresh empty bin
            (value 1.0). Every entry is >= item.

    Returns:
        One score per entry of `bins` (same shape, finite values). The item goes
        to the entry with the highest score.
    """
    post = bins - item
    # Highest score = smallest post-placement residual = tightest fit.
    return -post

# EVOLVE-BLOCK-END
