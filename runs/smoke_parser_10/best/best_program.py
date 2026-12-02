# EVOLVE-BLOCK-START
"""Priority function for online bin packing (Best Fit)."""

import numpy as np


def priority(item: float, bins: np.ndarray) -> np.ndarray:
    """Score every candidate bin for the arriving item; the highest wins.

    Uses the Best Fit rule: the item is assigned to the open bin with the
    smallest leftover space that can still accommodate it (tightest fit).

    Args:
        item: size of the arriving item, as a fraction of bin capacity.
        bins: remaining space of each open bin that can fit the item, in the
            order the bins were opened, followed by one fresh empty bin
            (value 1.0). Every entry is >= item.

    Returns:
        One score per entry of `bins` (same shape, finite values).
    """
    # Leftover space after placing the item in each candidate bin.
    leftovers = bins - item
    # Highest score = smallest leftover -> tightest fit.
    # np.argmax resolves ties to the earliest entry automatically.
    return -leftovers

# EVOLVE-BLOCK-END