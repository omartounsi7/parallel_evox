"""
Scheduling (parallel_evox addition, plan P4): which active strategy samples the next iteration.

Taken from my-evox's scheduler (its D20), without the bandit:

- **Warm-up first.** A strategy's first ``warm_up`` iterations are its warm-up (W, the same
  ``switch_interval`` that EvoX gives every strategy before judging it). Strategies in warm-up
  are served before the others, taking turns among themselves.
- **Then round-robin.** Once no strategy is in warm-up, all take turns in slot order.

An iteration here is one ``sample()`` of a strategy: one pass of EvoX's loop, whatever retries
it takes, as EvoX's own stagnation counter counts them. The scheduler counts them itself, each
time it chooses a strategy. There is no randomness: the same slots give the same order.

``choose`` has the signature ``PortfolioDatabase`` expects of its choose function.
"""

from __future__ import annotations

from typing import Dict, List, Optional

from skydiscover.optimize.search.evox.database.portfolio_database import Slot

ROUND_ROBIN = "round_robin"


class RoundRobin:
    """Warm-ups first, taking turns; then every strategy in turn, in slot order."""

    def __init__(self, warm_up: int):
        # W: the iterations a new strategy gets first
        self.warm_up: int = warm_up
        # The iterations each strategy has had, by strategy id
        self.counts: Dict[str, int] = {}
        # The strategy served last, and its position among the slots then
        self.last_served: Optional[str] = None
        self.last_position: Optional[int] = None

    def iterations(self, strategy_id: str) -> int:
        """The iterations this strategy has had."""
        return self.counts.get(strategy_id, 0)

    def in_warm_up(self, strategy_id: str) -> bool:
        """True while the strategy has had fewer than warm_up iterations."""
        return self.iterations(strategy_id) < self.warm_up

    def any_in_warm_up(self, slots: List[Slot]) -> bool:
        """True while some active strategy is in its warm-up."""
        return any(self.in_warm_up(slot.strategy_id) for slot in slots)

    def choose(self, slots: List[Slot]) -> Slot:
        """Return the slot that samples the next iteration, and count the iteration for it:
        the next one after the last served, in slot order, among those in warm-up if any."""
        if not slots:
            raise ValueError("No active strategy to choose from")
        warming = [slot for slot in slots if self.in_warm_up(slot.strategy_id)]
        chosen = self._next_after_last(slots, warming or slots)
        self.counts[chosen.strategy_id] = self.iterations(chosen.strategy_id) + 1
        self.last_served = chosen.strategy_id
        self.last_position = slots.index(chosen)
        return chosen

    def _next_after_last(self, slots: List[Slot], candidates: List[Slot]) -> Slot:
        """The first candidate after the slot served last, going round in slot order. If that
        strategy has left its slot, the search starts at the position it held: the strategy
        now there (its replacement, or the next one, moved up) was not served yet."""
        ids = [slot.strategy_id for slot in slots]
        if self.last_served in ids:
            start = ids.index(self.last_served) + 1
        elif self.last_position is not None:
            start = self.last_position
        else:
            start = 0
        candidate_ids = {slot.strategy_id for slot in candidates}
        for offset in range(len(slots)):
            slot = slots[(start + offset) % len(slots)]
            if slot.strategy_id in candidate_ids:
                return slot
        return candidates[0]


def new_scheduler(name: str, warm_up: int) -> RoundRobin:
    """Return the scheduler search.scheduler names."""
    if name == ROUND_ROBIN:
        return RoundRobin(warm_up)
    raise ValueError(f"Unknown scheduler {name!r}")
