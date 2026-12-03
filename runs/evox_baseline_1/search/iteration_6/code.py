# EVOLVE-BLOCK-START
import logging
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

from skydiscover.optimize.config import DatabaseConfig
from skydiscover.optimize.search.base_database import Program, ProgramDatabase

logger = logging.getLogger(__name__)


@dataclass
class EvolvedProgram(Program):
    """Program for the evolved database."""


class EvolvedProgramDatabase(ProgramDatabase):
    """Adaptive search database that avoids repeatedly mutating the same top program."""

    def __init__(self, name: str, config: DatabaseConfig):
        super().__init__(name, config)
        self.initial_program = None
        self.last_iteration = 0
        self.last_parent_id = ""
        self.last_context_ids: List[str] = []
        self.stagnation_counter = 0
        self.best_score: Optional[float] = None

    def _numeric_score(self, program: EvolvedProgram) -> Optional[float]:
        value = program.metrics.get("combined_score") if program.metrics else None
        if isinstance(value, (int, float)):
            return float(value)
        return None

    def add(self, program: EvolvedProgram, iteration: Optional[int] = None, **kwargs) -> str:
        """Add a program to the database."""
        if iteration == 0 or program.iteration_found == 0:
            self.initial_program = program

        self.programs[program.id] = program

        if iteration is not None:
            self.last_iteration = max(self.last_iteration, iteration)

        if self.config.db_path:
            self._save_program(program)

        self._update_best_program(program)

        score = self._numeric_score(program)
        if score is not None:
            if self.best_score is None or score > self.best_score:
                if self.best_score is not None:
                    improvement = score - self.best_score
                    meaningful = improvement > max(0.01, 0.01 * self.best_score)
                    if meaningful:
                        self.stagnation_counter = 0
                    else:
                        self.stagnation_counter += 1
                self.best_score = score
            else:
                self.stagnation_counter += 1

        logger.debug(f"Added program {program.id} to the evolve database")
        return program.id

    def sample(
        self, num_context_programs: Optional[int] = 4, **kwargs
    ) -> Tuple[Dict[str, EvolvedProgram], Dict[str, List[EvolvedProgram]]]:
        """
        Picks a parent and set of context programs.

        Uses stagnation to decide between refining and exploring. Context is a
        mix of top-scored programs and lower-scored programs to encourage diversity.
        """
        candidates = list(self.programs.values())
        if len(candidates) == 0:
            raise ValueError("No candidates available for sampling")

        scored = []
        for program in candidates:
            score = self._numeric_score(program)
            scored.append((program, score if score is not None else 0.0))
        scored.sort(key=lambda x: x[1], reverse=True)
        sorted_programs = [program for program, _ in scored]

        parent_label = ""
        if self.stagnation_counter >= 2:
            # Stuck: diverge from the recent parent space.
            parent_label = self.DIVERGE_LABEL
            top_pool = sorted_programs[: min(3, len(sorted_programs))]
            choices = [p for p in top_pool if p.id != self.last_parent_id]
            if len(choices) >= 2:
                parent = self.rng.choice(choices)
            elif len(choices) == 1:
                parent = choices[0]
            else:
                parent = self.rng.choice(sorted_programs)
        else:
            # Reasonably progressing: refine the current best, but avoid repeats.
            parent = sorted_programs[0]
            if parent.id == self.last_parent_id and len(sorted_programs) > 1:
                parent = sorted_programs[1]
            if self.stagnation_counter == 0:
                parent_label = self.REFINE_LABEL

        self.last_parent_id = parent.id

        context_pool = [p for p, _ in scored if p.id != parent.id]
        if len(context_pool) == 0:
            context_pool = candidates

        k = num_context_programs or 4
        k = max(0, min(k, len(context_pool)))
        examples: List[EvolvedProgram] = []
        if k > 0:
            top_count = min(2, len(context_pool))
            examples = list(context_pool[:top_count])
            if len(examples) < k:
                others = context_pool[top_count:]
                if len(others) > 0:
                    take = min(k - len(examples), len(others))
                    examples.extend(self.rng.sample(others, take))
            if len(examples) < k:
                pool = [p for p in context_pool if p.id not in {x.id for x in examples}]
                if len(pool) > 0:
                    take = min(k - len(examples), len(pool))
                    examples.extend(self.rng.sample(pool, take))
        examples = examples[:k]

        self.last_context_ids = [p.id for p in examples]

        parent_dict = {parent_label: parent}
        context_programs_dict = {"": examples}

        return parent_dict, context_programs_dict


# EVOLVE-BLOCK-END