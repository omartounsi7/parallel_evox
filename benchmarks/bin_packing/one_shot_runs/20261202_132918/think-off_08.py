# EVOLVE-BLOCK-START
"""Priority function for online bin packing (Best Fit)."""

import numpy as np


def priority(item: float, bins: np.ndarray) -> np.ndarray:
    """Score every candidate bin for the arriving item; the highest wins.

    Uses a Best Fit style heuristic: the item is placed into the open bin
    with the smallest remaining capacity that can accommodate it (tightest fit).
    The score for a bin with remaining capacity `rem` is `item - rem`, so higher
    scores correspond to tighter fits. Bins that cannot fit the item (rem < item)
    receive a very low score and will not be chosen.

    Args:
        item: size of the arriving item, as a fraction of bin capacity.
        bins: remaining space of each open bin that can fit the item, in the
            order the bins were opened, followed by one fresh empty bin
            (value 1.0). Every entry is >= item.

    Returns:
        One score per entry of `bins` (same shape, finite values).
    """
    # Best Fit: prefer the bin with the smallest remaining capacity that fits.
    # Score = item - rem, so higher score means smaller rem (tighter fit).
    # For bins that cannot fit, assign a very low (finite) score.
    scores = np.where(bins >= item, item - bins, -1e9)
    return scores

# EVOLVE-BLOCK-END
