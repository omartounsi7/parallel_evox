# EVOLVE-BLOCK-START
"""Priority function for online bin packing (starting point: First Fit)."""

import numpy as np


def priority(item: float, bins: np.ndarray) -> np.ndarray:
    """Score every candidate bin for the arriving item; the highest wins.

    Args:
        item: size of the arriving item, as a fraction of bin capacity.
        bins: remaining space of each open bin that can fit the item, in the
            order the bins were opened, followed by one fresh empty bin
            (value 1.0). Every entry is >= item.

    Returns:
        One score per entry of `bins` (same shape, finite values).
    """
    # Best Fit: prefer the bin with the least remaining space that can hold the item.
    return -np.asarray(bins, dtype=float)


# EVOLVE-BLOCK-END
