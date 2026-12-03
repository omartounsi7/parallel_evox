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
    """Adaptive database that balances exploitation and exploration."""

    def __init__(self, name: str, config: DatabaseConfig):
        super().__init__(name, config)
        self.initial_program = None
        self.best_score = None
        self.best_program_id = None
        self.stagnation_steps = 0
        self.parent_usage: Dict[str, int] = {}

    def _get_score(self, program: EvolvedProgram) -> Optional[float]:
        value = (program.metrics or {}).get("combined_score")
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return float(value)
        return None

    def add(self, program: EvolvedProgram, iteration: Optional[int] = None, **kwargs) -> str:
        if iteration == 0 or program.iteration_found == 0:
            self.initial_program = program

        self.programs[program.id] = program

        if iteration is not None:
            self.last_iteration = max(self.last_iteration, iteration)

        if self.config.db_path:
            self._save_program(program)

        self._update_best_program(program)

        score = self._get_score(program)
        if score is not None:
            if self.best_score is None or score > self.best_score:
                old_best = self.best_score
                self.best_score = score
                self.best_program_id = program.id
                if old_best is not None:
                    improvement = score - old_best
                    if improvement > max(0.01, 0.01 * abs(old_best)):
                        self.stagnation_steps = 0
                    else:
                        self.stagnation_steps += 1
                else:
                    self.stagnation_steps = 0

        if program.parent_id:
            self.parent_usage[program.parent_id] = self.parent_usage.get(program.parent_id, 0) + 1

        logger.debug(f"Added program {program.id} to the evolve database")
        return program.id

    def sample(self, num_context_programs: Optional[int] = 4, **kwargs) -> Tuple[Dict[str, EvolvedProgram], Dict[str, List[EvolvedProgram]]]:
        candidates = list(self.programs.values())
        if len(candidates) == 0:
            raise ValueError("No candidates available for sampling")

        valid = [(p, self._get_score(p)) for p in candidates]
        valid = [(p, s) for p, s in valid if s is not None]
        if not valid:
            parent = self.rng.choice(candidates)
            context = [p for p in candidates if p.id != parent.id]
            return {"": parent}, {"": context[: (num_context_programs or 4)]}

        valid.sort(key=lambda x: x[1], reverse=True)
        best = valid[0][0]
        sorted_candidates = [p for p, s in valid]

        parent = best
        if self.stagnation_steps > 0 and len(sorted_candidates) > 1:
            top = sorted_candidates[:3]
            exploration_pool = [p for p in top if p.id != best.id] or top
            parent = self.rng.choice(exploration_pool)

        parent_label = ""

        context = []
        context_ids = set()
        requested = num_context_programs or 4
        if best.id != parent.id and len(context) < requested:
            context.append(best)
            context_ids.add(best.id)
        low = sorted_candidates[-1] if len(sorted_candidates) > 1 else None
        if low is not None and low.id != parent.id and low.id != best.id and len(context) < requested:
            context.append(low)
            context_ids.add(low.id)
        others = [p for p in sorted_candidates if p.id != parent.id and p.id not in context_ids]
        self.rng.shuffle(others)
        for p in others:
            if len(context) >= requested:
                break
            context.append(p)
            context_ids.add(p.id)
        context = context[:requested]

        parent_dict = {parent_label: parent}
        context_programs_dict = {"": context}

        return parent_dict, context_programs_dict
# EVOLVE-BLOCK-END