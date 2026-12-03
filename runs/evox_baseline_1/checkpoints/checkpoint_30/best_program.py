# EVOLVE-BLOCK-START
"""Priority function for online bin packing (Best Fit)."""

import numpy as np


def priority(item: float, bins: np.ndarray) -> np.ndarray:
    """Score every candidate bin for the arriving item; the highest wins.

    Uses Best Fit: prefer the bin with the smallest remaining space after
    placement (tightest fit), which tends to reduce wasted space and improve
    packing efficiency.

    Args:
        item: size of the arriving item, as a fraction of bin capacity.
        bins: remaining space of each open bin that can fit the item, in the
            order the bins were opened, followed by one fresh empty bin
            (value 1.0). Every entry is >= item.

    Returns:
        One score per entry of `bins` (same shape, finite values).
    """
    # Score = item - bins; highest score corresponds to smallest remaining
    # after placement (tightest fit). Ties go to earliest entry via argmax.
    return item - bins

# EVOLVE-BLOCK-END