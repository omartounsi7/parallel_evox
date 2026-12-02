# EVOLVE-BLOCK-START
"""Priority function for online bin packing."""

import numpy as np


def priority(item: float, bins: np.ndarray) -> np.ndarray:
    """Score every candidate bin for the arriving item; the highest wins.

    Uses a Best Fit style score: the desirability of a bin increases as its
    remaining slack decreases. The returned score is ``item - slack``, so the
    bin with the smallest slack that can fit the item (the tightest fit) has the
    highest score.

    Args:
        item: Size of the arriving item, as a fraction of bin capacity.
        bins: Remaining space of each open bin that can fit the item, in the
            order the bins were opened, followed by one fresh empty bin (value 1.0).

    Returns:
        One score per entry of `bins` (same shape, finite values).
    """
    slack = np.asarray(bins, dtype=float)
    return item - slack

# EVOLVE-BLOCK-END
