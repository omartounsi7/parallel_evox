import numpy as np

def priority(item: float, bins: np.ndarray) -> np.ndarray:
    """Score candidate bins for the arriving item; the highest score wins.

    Uses Best Fit: the item is placed into the open bin with the smallest
    remaining space that can accommodate it, i.e. the bin minimizing the
    leftover (remaining - item). This tightens packing and reduces fragmentation
    compared to First Fit.

    Args:
        item: size of the arriving item, as a fraction of bin capacity.
        bins: remaining space of each open bin that can fit the item, in the
            order the bins were opened, followed by one fresh empty bin (value 1.0).

    Returns:
        One score per entry of `bins` (same shape, finite values). The highest
        score corresponds to the best bin (smallest leftover).
    """
    leftovers = bins - item
    # Highest score = smallest leftover = Best Fit.
    return -leftovers
