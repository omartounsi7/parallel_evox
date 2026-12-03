"""Tests for the Parallel EvoX scheduler (parallel_evox addition), step S2."""

from typing import List

import pytest

from skydiscover.optimize.config import DatabaseConfig
from skydiscover.optimize.search.base_database import Program
from skydiscover.optimize.search.evox.database.initial_search_strategy import (
    EvolvedProgram,
    EvolvedProgramDatabase,
)
from skydiscover.optimize.search.evox.database.portfolio_database import PortfolioDatabase, Slot
from skydiscover.optimize.search.evox.utils.scheduler import RoundRobin, new_scheduler


def slot(strategy_id: str) -> Slot:
    """A slot for scheduling only: the scheduler never touches the database."""
    return Slot(strategy_id, database=None, code="")  # type: ignore[arg-type]


def served(scheduler: RoundRobin, slots: List[Slot], times: int) -> List[str]:
    return [scheduler.choose(slots).strategy_id for _ in range(times)]


class TestWarmUp:
    def test_a_single_strategy_is_always_served(self):
        scheduler = RoundRobin(warm_up=3)
        assert served(scheduler, [slot("s0")], 5) == ["s0"] * 5

    def test_a_new_strategy_gets_its_warm_up_first(self):
        scheduler = RoundRobin(warm_up=3)
        slots = [slot("s0")]
        served(scheduler, slots, 3)
        slots.append(slot("s1"))
        assert scheduler.any_in_warm_up(slots)
        assert served(scheduler, slots, 3) == ["s1"] * 3
        assert not scheduler.any_in_warm_up(slots)
        assert served(scheduler, slots, 4) == ["s0", "s1", "s0", "s1"]

    def test_strategies_in_warm_up_take_turns(self):
        scheduler = RoundRobin(warm_up=2)
        slots = [slot("s0")]
        served(scheduler, slots, 2)
        slots += [slot("s1"), slot("s2")]
        assert served(scheduler, slots, 4) == ["s1", "s2", "s1", "s2"]
        assert served(scheduler, slots, 3) == ["s0", "s1", "s2"]

    def test_counts(self):
        scheduler = RoundRobin(warm_up=2)
        slots = [slot("s0"), slot("s1")]
        served(scheduler, slots, 3)
        assert scheduler.iterations("s0") == 2
        assert scheduler.iterations("s1") == 1
        assert not scheduler.in_warm_up("s0") and scheduler.in_warm_up("s1")

    def test_no_warm_up(self):
        scheduler = RoundRobin(warm_up=0)
        slots = [slot("s0"), slot("s1"), slot("s2")]
        assert served(scheduler, slots, 4) == ["s0", "s1", "s2", "s0"]


class TestSlotsChanging:
    def test_sequential_start_to_three_strategies(self):
        # Plan P5: the initial strategy alone, then one new strategy at a time
        scheduler = RoundRobin(warm_up=2)
        slots = [slot("s0")]
        order = served(scheduler, slots, 2)
        slots.append(slot("s1"))
        order += served(scheduler, slots, 2)
        slots.append(slot("s2"))
        order += served(scheduler, slots, 2)
        order += served(scheduler, slots, 6)
        assert order == ["s0", "s0", "s1", "s1", "s2", "s2"] + ["s0", "s1", "s2"] * 2

    def test_a_replacement_warms_up_then_the_turns_go_on(self):
        scheduler = RoundRobin(warm_up=2)
        slots = [slot("s0"), slot("s1"), slot("s2")]
        served(scheduler, slots, 6)  # all three warm up together, taking turns
        assert served(scheduler, slots, 2) == ["s0", "s1"]
        slots[1] = slot("s3")  # s1, served last, is replaced in its slot
        assert served(scheduler, slots, 2) == ["s3", "s3"]
        assert served(scheduler, slots, 3) == ["s2", "s0", "s3"]

    def test_a_replacement_waits_for_its_slots_turn(self):
        # Parallel EvoX's setting: warm-ups not exclusive. s1 is replaced in place just after
        # its turn: its slot has had that turn, so s2 goes next, then s0, then the replacement.
        scheduler = RoundRobin(warm_up=2, exclusive=False)
        slots = [slot("s0"), slot("s1"), slot("s2")]
        assert served(scheduler, slots, 2) == ["s0", "s1"]
        slots[1] = slot("s3")
        assert scheduler.in_warm_up("s3")
        assert served(scheduler, slots, 4) == ["s2", "s0", "s3", "s2"]

    def test_a_retired_strategy_without_replacement(self):
        scheduler = RoundRobin(warm_up=0)
        slots = [slot("s0"), slot("s1"), slot("s2")]
        assert served(scheduler, slots, 2) == ["s0", "s1"]
        del slots[1]  # s1, served last, leaves; s2 moves up to its position
        assert served(scheduler, slots, 3) == ["s2", "s0", "s2"]

    def test_no_slots(self):
        with pytest.raises(ValueError, match="No active strategy"):
            RoundRobin(warm_up=1).choose([])


class TestNotExclusive:
    def test_a_new_strategy_joins_the_turns(self):
        scheduler = RoundRobin(warm_up=3, exclusive=False)
        slots = [slot("s0")]
        served(scheduler, slots, 3)
        slots.append(slot("s1"))
        assert served(scheduler, slots, 4) == ["s1", "s0", "s1", "s0"]
        assert scheduler.in_warm_up("s1")  # 2 of its 3 warm-up iterations
        served(scheduler, slots, 1)
        assert not scheduler.any_in_warm_up(slots)


class TestWithThePortfolio:
    def test_the_portfolio_samples_in_the_schedulers_order(self):
        scheduler = RoundRobin(warm_up=2)
        initial = EvolvedProgramDatabase("evox", DatabaseConfig(random_seed=0))
        initial.add(Program(id="p0", solution="# p0", metrics={"combined_score": 0.5}), 0)
        portfolio = PortfolioDatabase.around(initial, "s0", "# initial", scheduler.choose)
        samplers = []
        for _ in range(2):
            portfolio.sample()
            samplers.append(portfolio.last_sampler)
        other = EvolvedProgramDatabase("evox", DatabaseConfig(random_seed=1))
        other._program_class = EvolvedProgram
        portfolio.add_slot("s1", other, "# other")
        for _ in range(4):
            portfolio.sample()
            samplers.append(portfolio.last_sampler)
        assert samplers == ["s0", "s0", "s1", "s1", "s0", "s1"]


class TestFactory:
    def test_round_robin(self):
        scheduler = new_scheduler("round_robin", warm_up=5)
        assert isinstance(scheduler, RoundRobin) and scheduler.warm_up == 5
        assert scheduler.exclusive
        assert not new_scheduler("round_robin", warm_up=5, exclusive=False).exclusive

    def test_unknown(self):
        with pytest.raises(ValueError, match="Unknown scheduler"):
            new_scheduler("bandit", warm_up=5)
