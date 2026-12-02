# EVOLVE-BLOCK-START
"""Priority function for online bin packing."""

import numpy as np


def priority(item: float, bins: np.ndarray) -> np.ndarray:
    """Score every candidate bin for the arriving item; the highest wins.

    Uses Best Fit: place the item into the open bin with the smallest
    remaining space that can still hold it (i.e. the bin leaving the least
    leftover waste after the placement).

    Args:
        item: size of the arriving item, as a fraction of bin capacity.
        bins: remaining space of each open bin that can fit the item, in the
            order the bins were opened, followed by one fresh empty bin
            (value 1.0). Every entry is >= item.

    Returns:
        One score per entry of `bins` (same shape, finite values).
    """
    leftover = bins - item
    # Highest score corresponds to the smallest leftover -> Best Fit.
    # np.argmax resolves ties in favour of the earliest entry.
    return -leftover

# EVOLVE-BLOCK-END
