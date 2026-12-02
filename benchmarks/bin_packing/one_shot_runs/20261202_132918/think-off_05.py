# EVOLVE-BLOCK-START
"""Priority function for online bin packing."""

import numpy as np


def priority(item: float, bins: np.ndarray) -> np.ndarray:
    """Score candidate bins using Best Fit: prefer the tightest fit.

    For each candidate bin, compute the residual after placing the item
    (`bins - item`). The bin with the smallest residual is the tightest fit and
    is most desirable, so we return the negative residual as the score. The
    highest score therefore corresponds to the tightest fit, and ties are
    resolved to the earliest bin by `np.argmax`.

    Args:
        item: size of the arriving item, as a fraction of bin capacity.
        bins: remaining space of each open bin that can fit the item, in the
            order the bins were opened, followed by one fresh empty bin
            (value 1.0). Every entry is >= item.

    Returns:
        One score per entry of `bins` (same shape, finite values).
    """
    if len(bins) == 0:
        return np.array([0.0])
    residual = bins - item
    return -residual

# EVOLVE-BLOCK-END
