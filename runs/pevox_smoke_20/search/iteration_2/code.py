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
    """Adaptive database that exploits best programs and explores diverse contexts."""

    def __init__(self, name: str, config: DatabaseConfig):
        super().__init__(name, config)
        self.initial_program = None
        self.best_score = None
        self.best_program_id = None
        self.initial_score = None
        self.stagnation_counter = 0
        self.meaningful_improvement_count = 0
        self.last_iteration = 0
        self.last_parent_id = None
        self.parent_history = []

    def _get_score(self, program: EvolvedProgram):
        value = program.metrics.get("combined_score") if program.metrics else None
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return float(value)
        return None

    def add(self, program: EvolvedProgram, iteration: Optional[int] = None, **kwargs) -> str:
        if iteration == 0 or program.iteration_found == 0:
            self.initial_program = program
            score = self._get_score(program)
            if score is not None:
                self.initial_score = score

        self.programs[program.id] = program
        if program.parent_id:
            self.last_parent_id = program.parent_id
            self.parent_history.append(program.parent_id)
        if iteration is not None:
            self.last_iteration = max(self.last_iteration, iteration)
        if self.config.db_path:
            self._save_program(program)

        score = self._get_score(program)
        if score is not None:
            if self.best_score is None or score > self.best_score:
                if self.best_score is None or (score - self.best_score) > max(0.01, 0.01 * self.best_score):
                    self.meaningful_improvement_count += 1
                    self.stagnation_counter = 0
                else:
                    self.stagnation_counter += 1
                self.best_score = score
                self.best_program_id = program.id
            else:
                self.stagnation_counter += 1

        self._update_best_program(program)
        logger.debug(f"Added program {program.id} to the evolve database")
        return program.id

    def sample(self, num_context_programs: Optional[int] = 4, **kwargs) -> Tuple[Dict[str, EvolvedProgram], Dict[str, List[EvolvedProgram]]]:
        candidates = list(self.programs.values())
        if len(candidates) == 0:
            raise ValueError("No candidates available for sampling")

        valid = [p for p in candidates if self._get_score(p) is not None]
        pool = valid if valid else candidates
        sorted_pool = sorted(pool, key=lambda p: self._get_score(p) or 0.0, reverse=True)

        stagnating = self.stagnation_counter >= 2 or (
            self.best_score is not None
            and self.initial_score is not None
            and (self.best_score - self.initial_score) < 0.005
        )

        if stagnating:
            top_candidates = sorted_pool[:min(2, len(sorted_pool))]
            parent = self.rng.choice(top_candidates) if top_candidates else self.rng.choice(pool)
            parent_label = self.DIVERGE_LABEL
            context: List[EvolvedProgram] = []
        else:
            parent = sorted_pool[0] if sorted_pool else self.rng.choice(pool)
            parent_label = self.REFINE_LABEL if self.meaningful_improvement_count > 0 else ""
            context_pool = [p for p in pool if p.id != parent.id]
            if not context_pool:
                context_pool = pool
            context = []
            desired = num_context_programs or 0
            if desired > 0:
                context_pool_sorted = sorted(context_pool, key=lambda p: self._get_score(p) or 0.0, reverse=True)
                if len(context_pool_sorted) > 1:
                    top = context_pool_sorted[0]
                    context.append(top)
                    bottom = context_pool_sorted[-1]
                    if bottom.id != top.id:
                        context.append(bottom)
                    remaining = [p for p in context_pool_sorted if p.id not in {top.id, bottom.id}]
                    self.rng.shuffle(remaining)
                    while len(context) < desired and remaining:
                        context.append(remaining.pop())
                    context = context[:desired]
                else:
                    context = context_pool_sorted[:desired]
            else:
                context = []

        parent_dict = {parent_label: parent}
        context_programs_dict = {"": context}

        return parent_dict, context_programs_dict
# EVOLVE-BLOCK-END