# EVOLVE-BLOCK-START
"""Priority function for online bin packing."""

import numpy as np


def priority(item: float, bins: np.ndarray) -> np.ndarray:
    """Score every candidate bin for the arriving item; the highest wins.

    Uses a new scoring rule based on a weighted waste penalty combined with a
    product bonus. For a bin with remaining space ``b`` that fits the item, the
    score is computed as::

        score = -(b - item) * (1 + item) + ALPHA * b * (1 - item)

    where ``ALPHA = 1.5``. The first term penalizes the immediate waste
    ``(b - item)`` and grows with the item size, encouraging tight fits for
    larger items. The second term provides a bonus that scales with the
    remaining space and the complement of the item size, creating a smooth
    crossover that favors slightly more spacious bins for small items while
    still strongly preferring tight fits otherwise.

    Args:
        item: size of the arriving item, as a fraction of bin capacity.
        bins: remaining space of each open bin that can fit the item, in the
            order the bins were opened, followed by one fresh empty bin
            (value 1.0). Every entry is >= item.

    Returns:
        One score per entry of `bins` (same shape, finite values). The highest
        score corresponds to the chosen bin.
    """
    b = np.asarray(bins, dtype=float)
    scores = np.full(b.shape, -1e9, dtype=float)
    fitting = b >= item
    if np.any(fitting):
        w = b[fitting] - item
        scores[fitting] = -w * (1.0 + item) + 1.5 * b[fitting] * (1.0 - item)
    return scores

# EVOLVE-BLOCK-END