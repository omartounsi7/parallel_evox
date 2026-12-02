# system

You are an expert in online algorithms and combinatorial optimization.
Only change code within EVOLVE-BLOCK-START and EVOLVE-BLOCK-END.

**TASK:** Improve the `priority(item, bins)` function used for ONLINE bin packing.
Items arrive one at a time and must be placed immediately and permanently. For each
arriving item, `priority` is called with:
- `item`: the item's size as a fraction of the bin capacity, in (0, 1].
- `bins`: a numpy array with the remaining space (fraction of capacity) of every open
  bin that can fit the item, in the order the bins were opened, followed by one fresh
  empty bin (value 1.0). Choosing the last entry opens a new bin.
It must return a numpy array of the same shape with finite scores; the item goes to the
entry with the highest score (ties go to the earliest entry). The function sees no
other information and should not keep state between calls.

**GOAL:** use as few bins as possible. The score of an instance is
lower_bound / bins_used (1.0 is perfect), where lower_bound = ceil(total size / capacity).
The combined score is the mean over four instance families (each also reported as its
own metric):
- uniform: 500 items with sizes uniform in about [0.13, 0.67].
- weibull: 1000 items with Weibull-distributed sizes (mean about 0.40).
- triplets: 300 items with sizes in about [0.25, 0.49].
- staged: 500 items with sizes in [0.1, 0.4] arrive first, then 250 items with sizes in
  [0.5, 0.7].
The same function is used for all families, so it must work well on every one of them.

The starting program is First Fit. Classic alternatives include Best Fit, but much
better rules exist. Keep the function fast: it is called once per item.

# user

# Current Solution Information
- Main Metrics: 
  - uniform: 0.9460
  - weibull: 0.9540
  - triplets: 0.9043
  - staged: 0.7213
  - combined_score: 0.8814
- Focus areas: improve combined_score

# Program Generation History
## Previous Attempts

No previous attempts.



# Current Program
```python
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
    # First Fit: prefer the bin that was opened earliest.
    return -np.arange(len(bins), dtype=float)


# EVOLVE-BLOCK-END
```

# Task
Suggest improvements to the program that will improve its COMBINED_SCORE.
The system maintains diversity across these dimensions: score, complexity.
Different solutions with similar combined_score but different features are valuable.

Provide the complete new program solution.

IMPORTANT: Make sure your rewritten program maintains the same inputs and outputs
as the original program, but with improved internal implementation.

```python
# Your rewritten program here
```

**CRITICAL**: Be thoughtful about your changes and explain your reasoning thoroughly.
Include a concise docstring at the start of functions describing the exact approach taken.

IMPORTANT: If an instruction header of "## IMPORTANT: ..." is given below the "# Current Solution", you MUST follow it. Otherwise, 
focus on targeted improvements of the program. 

