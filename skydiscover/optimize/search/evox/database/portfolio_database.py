"""
The portfolio database (parallel_evox addition, plan P2 and P3): K search strategies over one
shared pool of solutions.

In skydiscover a search strategy *is* a database (an ``EvolvedProgramDatabase`` with ``add`` and
``sample``). With K > 1 strategies active at once, the controller's ``self.database`` is a
``PortfolioDatabase`` instead:

- it is the **pool**: it stores every program itself, and everything the runner and the
  controller read (``programs``, the best program, ``save``/``load``, statistics) is the pool's;
- ``add(program)`` stores the program in the pool, then gives each strategy its own copy, through
  that strategy's ``add``, so every strategy sees every child;
- ``sample()`` asks a scheduler which slot chooses this iteration, and returns that strategy's
  ``sample()``;
- the next program added after a ``sample()`` is the child of that iteration: it is tagged with
  the strategy that sampled its parent, and with the strategy that produced the parent.

A strategy whose ``add`` raises is noted in ``slot_errors`` and the program still reaches the
other strategies; the controller decides what to do with it (plan P9). A ``sample`` that raises
propagates, with ``last_sampler`` naming the strategy, as skydiscover's controller expects.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional, Tuple, Union

from skydiscover.optimize.config import DatabaseConfig
from skydiscover.optimize.search.base_database import Program, ProgramDatabase

logger = logging.getLogger(__name__)

# The metadata keys a child is tagged with
STRATEGY_ID = "strategy_id"
PARENT_STRATEGY_ID = "parent_strategy_id"


@dataclass
class Slot:
    """One active strategy: its id, its database (the strategy itself) and its code."""

    strategy_id: str
    database: ProgramDatabase
    code: str


# Chooses the slot that samples the next iteration
Choose = Callable[[List[Slot]], Slot]


def first_slot(slots: List[Slot]) -> Slot:
    """The default choice, for a portfolio of one strategy: the first slot."""
    return slots[0]


class PortfolioDatabase(ProgramDatabase):
    """The shared pool of solutions, and the K strategies that sample from it."""

    def __init__(self, name: str, config: DatabaseConfig, choose: Choose = first_slot):
        super().__init__(name, config)
        self.choose: Choose = choose
        # The active strategies, in slot order
        self.slots: List[Slot] = []
        # The strategy that answered the last sample(); None once its child is added
        self.last_sampler: Optional[str] = None
        # The strategy that answered the last sample(), kept after its child is added: the
        # controller reads it after each pass, and sets it to None before the next
        self.pass_sampler: Optional[str] = None
        # (strategy id, program id, error) for each add() a strategy failed
        self.slot_errors: List[Tuple[str, str, Exception]] = []

    @classmethod
    def around(
        cls,
        database: ProgramDatabase,
        strategy_id: str,
        code: str,
        choose: Choose = first_slot,
    ) -> PortfolioDatabase:
        """Return a portfolio whose pool holds a copy of database's programs, and whose one slot
        is database itself (it already holds them): how a run turns the initial strategy, built
        and filled by the runner, into a portfolio."""
        portfolio = cls(database.name, database.config, choose)
        portfolio.language = database.language
        for program in sorted(database.programs.values(), key=lambda p: p.iteration_found):
            portfolio._store(copy_for(portfolio, program), program.iteration_found)
        portfolio.last_iteration = database.last_iteration
        portfolio.initial_program_id = database.initial_program_id
        portfolio.initial_program_score = database.initial_program_score
        portfolio.prompts_by_program = database.prompts_by_program
        portfolio.add_slot(strategy_id, database, code, migrate=False)
        return portfolio

    # ------------------------------------------------------------------
    # The slots
    # ------------------------------------------------------------------

    def slot(self, strategy_id: str) -> Slot:
        """Return the active strategy with this id."""
        for slot in self.slots:
            if slot.strategy_id == strategy_id:
                return slot
        raise KeyError(f"No active strategy {strategy_id}")

    def add_slot(
        self,
        strategy_id: str,
        database: ProgramDatabase,
        code: str,
        migrate: bool = True,
        position: Optional[int] = None,
    ) -> Slot:
        """Deploy a strategy into a slot, at position (the end by default).

        With migrate, the strategy first receives a copy of every program of the pool, in the
        order they were found, as skydiscover's EvoX migrates programs into a new strategy; an
        exception there propagates and the strategy is not deployed.
        """
        if any(slot.strategy_id == strategy_id for slot in self.slots):
            raise ValueError(f"Strategy {strategy_id} is already active")
        if migrate:
            for program in sorted(self.programs.values(), key=lambda p: p.iteration_found):
                database.add(copy_for(database, program), iteration=program.iteration_found)
        slot = Slot(strategy_id, database, code)
        self.slots.insert(len(self.slots) if position is None else position, slot)
        return slot

    def remove_slot(self, strategy_id: str) -> Tuple[int, Slot]:
        """Retire a strategy: return its position and its slot, now empty."""
        slot = self.slot(strategy_id)
        position = self.slots.index(slot)
        self.slots.remove(slot)
        return position, slot

    def take_slot_errors(self) -> List[Tuple[str, str, Exception]]:
        """Return the strategies' add() failures noted so far, and forget them."""
        errors, self.slot_errors = self.slot_errors, []
        return errors

    # ------------------------------------------------------------------
    # The database interface
    # ------------------------------------------------------------------

    def add(self, program: Program, iteration: Optional[int] = None, **kwargs: Any) -> str:
        """Store a program in the pool and give every strategy a copy of it.

        The first program added after a sample() is that iteration's child: it is tagged with
        the strategy that sampled its parent and the strategy that produced the parent.
        """
        if self.last_sampler is not None and program.id not in self.programs:
            parent = self.programs.get(program.parent_id or "")
            program.metadata[STRATEGY_ID] = self.last_sampler
            program.metadata[PARENT_STRATEGY_ID] = (
                parent.metadata.get(STRATEGY_ID) if parent is not None else None
            )
            self.last_sampler = None
        self._store(program, iteration)
        for slot in self.slots:
            try:
                slot.database.add(copy_for(slot.database, program), iteration=iteration)
            except Exception as error:  # a strategy's own code failed
                logger.warning(
                    "Strategy %s failed to add program %s: %s", slot.strategy_id, program.id, error
                )
                self.slot_errors.append((slot.strategy_id, program.id, error))
        return program.id

    def sample(self, num_context_programs: Optional[int] = 4, **kwargs: Any) -> Tuple[
        Union[Program, Dict[str, Program]],
        Union[List[Program], Dict[str, List[Program]]],
    ]:
        """Ask the scheduled strategy for a parent and context programs."""
        if not self.slots:
            raise ValueError("No active strategy to sample from")
        slot = self.choose(self.slots)
        self.last_sampler = slot.strategy_id
        self.pass_sampler = slot.strategy_id
        return slot.database.sample(num_context_programs=num_context_programs, **kwargs)

    def _store(self, program: Program, iteration: Optional[int]) -> None:
        """Keep a program in the pool, as skydiscover's initial strategy keeps one."""
        self.programs[program.id] = program
        if iteration is not None:
            self.last_iteration = max(self.last_iteration, iteration)
        if self.config.db_path:
            self._save_program(program)
        self._update_best_program(program)


def copy_for(database: ProgramDatabase, program: Program) -> Program:
    """Return a copy of program as database's program class: each strategy and the pool hold
    their own copies, so that none can change another's."""
    program_class = getattr(database, "_program_class", None) or Program
    return program_class.from_dict(program.to_dict())
