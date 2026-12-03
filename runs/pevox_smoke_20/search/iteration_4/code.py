# EVOLVE-BLOCK-START
import logging
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

from skydiscover.optimize.config import DatabaseConfig
from skydiscover.optimize.search.base_database import Program, ProgramDatabase

logger = logging.getLogger(__name__)


@dataclass
class EvolvedProgram(Program):
    """Program for the evolved database."""


class EvolvedProgramDatabase(ProgramDatabase):
    """Adaptive database that selects diverse parents and contexts."""

    def __init__(self, name: str, config: DatabaseConfig):
        super().__init__(name, config)
        self.initial_program = None
        self.best_score: Optional[float] = None
        self.initial_score: Optional[float] = None
        self.best_program_id: Optional[str] = None
        self.best_history: List[Tuple[Optional[int], str, float]] = []
        self.iterations_since_improvement = 0
        self.last_improvement_iteration: Optional[int] = None
        self.parent_usage: Dict[str, int] = {}
        self.context_usage: Dict[str, int] = {}
        self.last_parent_id: Optional[str] = None
        self.last_context_ids: List[str] = []
        self.stagnation_threshold = 2
        self.improvement_threshold = 0.01

    def _get_score(self, program: EvolvedProgram) -> Optional[float]:
        metrics = getattr(program, "metrics", None)
        if not isinstance(metrics, dict):
            return None
        value = metrics.get("combined_score")
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return None
        return float(value)

    def add(self, program: EvolvedProgram, iteration: Optional[int] = None, **kwargs: Any) -> str:
        if iteration == 0 or program.iteration_found == 0:
            self.initial_program = program
            score = self._get_score(program)
            if score is not None:
                self.initial_score = score

        self.programs[program.id] = program

        if iteration is not None:
            self.last_iteration = max(self.last_iteration, iteration)

        if self.config.db_path:
            self._save_program(program)

        self._update_best_program(program)

        score = self._get_score(program)
        if score is not None:
            if self.best_score is None or score > self.best_score:
                if self.best_score is None:
                    meaningful = True
                else:
                    improvement = score - self.best_score
                    meaningful = improvement > self.improvement_threshold and improvement > 0.01 * abs(self.best_score)
                if meaningful:
                    self.iterations_since_improvement = 0
                    self.last_improvement_iteration = iteration
                    self.best_history.append((iteration, program.id, score))
                else:
                    self.iterations_since_improvement += 1
                self.best_score = score
                self.best_program_id = program.id
            else:
                self.iterations_since_improvement += 1

        if program.parent_id:
            self.parent_usage[program.parent_id] = self.parent_usage.get(program.parent_id, 0) + 1
        for context_id in program.other_context_ids or []:
            self.context_usage[context_id] = self.context_usage.get(context_id, 0) + 1
        self.last_parent_id = program.parent_id
        self.last_context_ids = list(program.other_context_ids or [])

        logger.debug(f"Added program {program.id} to the evolve database")
        return program.id

    def _select_parent(self, candidates: List[EvolvedProgram]) -> Tuple[EvolvedProgram, str]:
        scored = sorted(candidates, key=lambda p: self._get_score(p) or float("-inf"), reverse=True)
        top = scored[:3]
        pool = top
        if len(pool) > 1 and self.last_parent_id:
            filtered = [p for p in pool if p.id != self.last_parent_id]
            if filtered:
                pool = filtered
        parent = self.rng.choice(pool)

        if self.iterations_since_improvement >= self.stagnation_threshold:
            return parent, self.DIVERGE_LABEL
        if self.last_improvement_iteration is not None and self.iterations_since_improvement == 0:
            return parent, self.REFINE_LABEL
        return parent, ""

    def _select_context(self, candidates: List[EvolvedProgram], parent: EvolvedProgram, num_context_programs: Optional[int]) -> List[EvolvedProgram]:
        num_context = num_context_programs if num_context_programs is not None else 4
        pool = [p for p in candidates if p.id != parent.id]
        if not pool:
            pool = candidates
        k = max(0, min(num_context, len(pool)))
        if k == 0:
            return []
        if len(pool) <= k:
            return self.rng.sample(pool, len(pool))
        scored = sorted(pool, key=lambda p: self._get_score(p) or float("-inf"), reverse=True)
        top = scored[:1]
        bottom = scored[-1:]
        mid = [p for p in scored if p.id not in {x.id for x in top} and p.id not in {x.id for x in bottom}]
        self.rng.shuffle(mid)
        examples = top + bottom
        if len(examples) < k:
            need = k - len(examples)
            examples.extend(mid[:need])
        if len(examples) < k:
            remaining = [p for p in pool if p.id not in {x.id for x in examples}]
            self.rng.shuffle(remaining)
            examples.extend(remaining[:k - len(examples)])
        return examples[:k]

    def sample(self, num_context_programs: Optional[int] = 4, **kwargs) -> Tuple[Dict[str, EvolvedProgram], Dict[str, List[EvolvedProgram]]]:
        candidates = list(self.programs.values())
        if len(candidates) == 0:
            raise ValueError("No candidates available for sampling")

        parent, parent_label = self._select_parent(candidates)

        if parent_label in (self.DIVERGE_LABEL, self.REFINE_LABEL):
            context_programs_dict = {"": []}
        else:
            examples = self._select_context(candidates, parent, num_context_programs)
            context_programs_dict = {"": examples}

        parent_dict = {parent_label: parent}
        return parent_dict, context_programs_dict


# EVOLVE-BLOCK-END