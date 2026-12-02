"""Bin-packing instances for the 4 families of the suite.

Every instance is generated from a fixed seed, so the suite is the same on
every machine. Item sizes are integers; each instance has its own capacity.

Two splits use different seeds:
  - "train":   what the search optimises (shown to the search as metrics)
  - "heldout": only used at report time, to check the gains generalise
"""

from dataclasses import dataclass

import numpy as np

FAMILIES = ("uniform", "weibull", "triplets", "staged")
INSTANCES_PER_FAMILY = 5
SPLIT_SEED_OFFSET = {"train": 0, "heldout": 1000}


@dataclass(frozen=True)
class Instance:
    name: str
    family: str
    capacity: int
    items: np.ndarray  # integer sizes, in arrival order


def uniform(rng: np.random.Generator) -> tuple[int, np.ndarray]:
    """OR-Library style: capacity 150, sizes uniform in [20, 100]."""
    return 150, rng.integers(20, 101, size=500)


def weibull(rng: np.random.Generator) -> tuple[int, np.ndarray]:
    """FunSearch style: capacity 100, sizes ~ Weibull(shape 3, scale 45)."""
    sizes = np.round(45 * rng.weibull(3.0, size=1000))
    return 100, np.clip(sizes, 1, 100).astype(int)


def triplets(rng: np.random.Generator) -> tuple[int, np.ndarray]:
    """Falkenauer style: capacity 1000, built so the optimum puts exactly 3
    items in every bin (optimum = n / 3 bins, no space wasted)."""
    items = []
    for _ in range(100):
        first = rng.integers(380, 491)
        space = 1000 - first
        second = rng.integers(250, space // 2 + 1)
        items += [first, second, space - second]
    return 1000, rng.permutation(np.array(items))


def staged(rng: np.random.Generator) -> tuple[int, np.ndarray]:
    """Capacity 100, built so the optimum is exactly 250 bins, each holding
    one large item in [50, 70] and two small items filling the rest. All
    small items arrive first, then all large ones: the classic adversarial
    order for online packing (packing small items tightly leaves no room
    for the large ones)."""
    larges, smalls = [], []
    for _ in range(250):
        large = rng.integers(50, 71)
        space = 100 - large
        first_small = rng.integers(10, space - 10 + 1)
        larges.append(large)
        smalls += [first_small, space - first_small]
    return 100, np.concatenate([rng.permutation(smalls), rng.permutation(larges)])


GENERATORS = {"uniform": uniform, "weibull": weibull, "triplets": triplets, "staged": staged}


def load_instances(split: str = "train") -> list[Instance]:
    """All instances of one split, grouped by family."""
    offset = SPLIT_SEED_OFFSET[split]
    instances = []
    for family_index, family in enumerate(FAMILIES):
        for i in range(INSTANCES_PER_FAMILY):
            seed = offset + 100 * family_index + i
            capacity, items = GENERATORS[family](np.random.default_rng(seed))
            instances.append(Instance(f"{family}_{split}_{i}", family, capacity, items))
    return instances
