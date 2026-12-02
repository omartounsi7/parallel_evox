import numpy as np

def priority(item: float, bins: np.ndarray) -> np.ndarray:
    rem = np.asarray(bins, dtype=float)
    scores = np.full(rem.shape, -1.0, dtype=float)
    fitting = rem >= item
    scores[fitting] = item - rem[fitting]
    return scores
