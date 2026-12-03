"""Tests for the portfolio database (parallel_evox addition), step S1."""

import itertools
from typing import List

import pytest

from skydiscover.optimize.config import DatabaseConfig
from skydiscover.optimize.search.base_database import Program, ProgramDatabase
from skydiscover.optimize.search.evox.database.initial_search_strategy import (
    EvolvedProgram,
    EvolvedProgramDatabase,
)
from skydiscover.optimize.search.evox.database.portfolio_database import (
    PARENT_STRATEGY_ID,
    STRATEGY_ID,
    PortfolioDatabase,
    Slot,
)


class BestStrategy(EvolvedProgramDatabase):
    """A strategy that always samples the best program, without context programs."""

    def sample(self, num_context_programs=4, **kwargs):
        return {"": self.get_best_program()}, {"": []}


class BrokenAddStrategy(EvolvedProgramDatabase):
    """A strategy whose add() fails on programs found after iteration 0."""

    def add(self, program, iteration=None, **kwargs):
        if program.iteration_found > 0:
            raise RuntimeError("broken add")
        return super().add(program, iteration=iteration, **kwargs)


def strategy(cls=EvolvedProgramDatabase, seed: int = 0) -> ProgramDatabase:
    db = cls("evox", DatabaseConfig(random_seed=seed))
    db._program_class = EvolvedProgram
    return db


def program(pid: str, score: float, iteration: int, parent_id=None) -> Program:
    return Program(
        id=pid,
        solution=f"# {pid}",
        metrics={"combined_score": score},
        iteration_found=iteration,
        parent_id=parent_id,
    )


def alternate() -> "callable":
    """A choose function that serves the slots in turn."""
    turn = itertools.count()
    return lambda slots: slots[next(turn) % len(slots)]


def seeded_portfolio(choose=None) -> PortfolioDatabase:
    """The runner's situation: the initial strategy holds the initial program."""
    initial = strategy()
    initial.add(program("p0", 0.5, 0), iteration=0)
    initial.initial_program_id = "p0"
    initial.initial_program_score = 0.5
    if choose is None:
        return PortfolioDatabase.around(initial, "s0", "# initial strategy")
    return PortfolioDatabase.around(initial, "s0", "# initial strategy", choose)


def parent_id_of(sampled) -> str:
    parent, _ = sampled
    return (list(parent.values())[0] if isinstance(parent, dict) else parent).id


class TestAround:
    def test_pool_copies_the_initial_strategy(self):
        portfolio = seeded_portfolio()
        initial = portfolio.slots[0].database
        assert list(portfolio.programs) == ["p0"]
        assert portfolio.programs["p0"] is not initial.programs["p0"]
        assert portfolio.best_program_id == "p0"
        assert portfolio.initial_program_id == "p0"
        assert portfolio.initial_program_score == 0.5

    def test_the_slot_is_the_initial_strategy_itself(self):
        initial = strategy()
        initial.add(program("p0", 0.5, 0), iteration=0)
        portfolio = PortfolioDatabase.around(initial, "s0", "# code")
        assert [slot.strategy_id for slot in portfolio.slots] == ["s0"]
        assert portfolio.slots[0].database is initial
        assert list(initial.programs) == ["p0"]  # not migrated a second time


class TestSlots:
    def test_add_slot_migrates_the_pool(self):
        portfolio = seeded_portfolio()
        portfolio.add(program("p1", 0.6, 1), iteration=1)
        new = strategy(BestStrategy)
        portfolio.add_slot("s1", new, "# best")
        assert set(new.programs) == {"p0", "p1"}
        assert isinstance(new.programs["p1"], EvolvedProgram)

    def test_add_slot_without_migration(self):
        portfolio = seeded_portfolio()
        new = strategy()
        portfolio.add_slot("s1", new, "# code", migrate=False)
        assert new.programs == {}

    def test_positions_and_removal(self):
        portfolio = seeded_portfolio()
        portfolio.add_slot("s1", strategy(), "# 1")
        portfolio.add_slot("s2", strategy(), "# 2")
        position, slot = portfolio.remove_slot("s1")
        assert position == 1 and isinstance(slot, Slot) and slot.strategy_id == "s1"
        portfolio.add_slot("s3", strategy(), "# 3", position=position)
        assert [s.strategy_id for s in portfolio.slots] == ["s0", "s3", "s2"]

    def test_duplicate_strategy_refused(self):
        portfolio = seeded_portfolio()
        with pytest.raises(ValueError, match="already active"):
            portfolio.add_slot("s0", strategy(), "# again")


class TestAdd:
    def test_every_strategy_gets_its_own_copy(self):
        portfolio = seeded_portfolio()
        portfolio.add_slot("s1", strategy(BestStrategy), "# best")
        child = program("p1", 0.7, 1, parent_id="p0")
        portfolio.add(child, iteration=1)
        copies = [slot.database.programs["p1"] for slot in portfolio.slots]
        assert portfolio.programs["p1"] is child
        assert all(copy is not child for copy in copies)
        assert copies[0] is not copies[1]
        copies[0].metadata["touched"] = True  # a strategy changing its copy
        assert "touched" not in child.metadata and "touched" not in copies[1].metadata

    def test_pool_tracks_best_and_last_iteration(self):
        portfolio = seeded_portfolio()
        portfolio.add(program("p1", 0.9, 4), iteration=4)
        portfolio.add(program("p2", 0.8, 5), iteration=5)
        assert portfolio.get_best_program().id == "p1"
        assert portfolio.last_iteration == 5

    def test_a_failing_strategy_does_not_stop_the_others(self):
        portfolio = seeded_portfolio()
        portfolio.add_slot("broken", strategy(BrokenAddStrategy), "# broken")
        portfolio.add_slot("s2", strategy(), "# fine")
        portfolio.add(program("p1", 0.7, 1), iteration=1)
        assert "p1" in portfolio.programs
        assert "p1" in portfolio.slot("s2").database.programs
        errors = portfolio.take_slot_errors()
        assert [(sid, pid) for sid, pid, _ in errors] == [("broken", "p1")]
        assert portfolio.take_slot_errors() == []


class TestSampleAndTags:
    def test_sample_asks_the_chosen_strategy(self):
        portfolio = seeded_portfolio(alternate())
        portfolio.add(program("p1", 0.9, 1), iteration=1)
        portfolio.add_slot("best", strategy(BestStrategy), "# best")
        samplers: List[str] = []
        for _ in range(4):
            sampled = portfolio.sample(num_context_programs=2)
            samplers.append(portfolio.last_sampler)
            if portfolio.last_sampler == "best":
                assert parent_id_of(sampled) == "p1"
        assert samplers == ["s0", "best", "s0", "best"]

    def test_the_child_is_tagged_with_its_strategy_and_its_parents(self):
        portfolio = seeded_portfolio(alternate())
        portfolio.add_slot("best", strategy(BestStrategy), "# best")

        portfolio.sample()  # s0 samples p0, the initial program
        portfolio.add(program("p1", 0.6, 1, parent_id="p0"), iteration=1)
        portfolio.sample()  # "best" samples p1, made by s0
        portfolio.add(program("p2", 0.7, 2, parent_id="p1"), iteration=2)

        p1, p2 = portfolio.programs["p1"], portfolio.programs["p2"]
        assert p1.metadata[STRATEGY_ID] == "s0"
        assert p1.metadata[PARENT_STRATEGY_ID] is None  # the initial program has no strategy
        assert p2.metadata[STRATEGY_ID] == "best"
        assert p2.metadata[PARENT_STRATEGY_ID] == "s0"
        # every strategy's copy carries the tags too
        assert portfolio.slot("s0").database.programs["p2"].metadata[STRATEGY_ID] == "best"

    def test_only_the_child_of_a_sample_is_tagged(self):
        portfolio = seeded_portfolio()
        portfolio.add(program("p1", 0.6, 1), iteration=1)  # no sample before it
        portfolio.sample()
        portfolio.add(program("p2", 0.6, 2), iteration=2)
        portfolio.add(program("p3", 0.6, 3), iteration=3)  # a second add, not the child
        assert STRATEGY_ID not in portfolio.programs["p1"].metadata
        assert portfolio.programs["p2"].metadata[STRATEGY_ID] == "s0"
        assert STRATEGY_ID not in portfolio.programs["p3"].metadata

    def test_sample_without_strategies_fails(self):
        portfolio = PortfolioDatabase("evox", DatabaseConfig())
        with pytest.raises(ValueError, match="No active strategy"):
            portfolio.sample()

    def test_a_failing_sample_names_its_strategy(self):
        class BrokenSample(EvolvedProgramDatabase):
            def sample(self, num_context_programs=4, **kwargs):
                raise RuntimeError("broken sample")

        portfolio = seeded_portfolio()
        portfolio.remove_slot("s0")
        portfolio.add_slot("broken", strategy(BrokenSample), "# broken")
        with pytest.raises(RuntimeError, match="broken sample"):
            portfolio.sample()
        assert portfolio.last_sampler == "broken"


class TestCheckpoint:
    def test_save_and_load_keep_the_pool_and_its_tags(self, tmp_path):
        portfolio = seeded_portfolio()
        portfolio.sample()
        portfolio.add(program("p1", 0.8, 1, parent_id="p0"), iteration=1)
        portfolio.save(str(tmp_path), iteration=1)

        loaded = PortfolioDatabase("evox", DatabaseConfig())
        loaded.load(str(tmp_path))
        assert set(loaded.programs) == {"p0", "p1"}
        assert loaded.programs["p1"].metadata[STRATEGY_ID] == "s0"
        assert loaded.best_program_id == "p1"
        assert loaded.last_iteration == 1
