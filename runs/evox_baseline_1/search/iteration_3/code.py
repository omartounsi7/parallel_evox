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
    """Adaptive parent/context selection for the evolved program database."""

    def __init__(self, name: str, config: DatabaseConfig):
        super().__init__(name, config)
        self.initial_program = None
        self.best_score = None
        self.best_program_id = None
        self.score_history = []
        self.stagnation_counter = 0
        self.last_improvement_iteration = None
        self.last_improvement_score = None
        self.parent_usage_counts = {}
        self.last_parent_id = None
        self.last_context_ids = []

    def _safe_score(self, program: EvolvedProgram) -> Optional[float]:
        metrics = getattr(program, "metrics", None)
        if not isinstance(metrics, dict):
            return None
        value = metrics.get("combined_score")
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return None
        return float(value)

    def add(self, program: EvolvedProgram, iteration: Optional[int] = None, **kwargs) -> str:
        if iteration == 0 or program.iteration_found == 0:
            self.initial_program = program

        self.programs[program.id] = program

        if iteration is not None:
            self.last_iteration = max(self.last_iteration, iteration)

        if self.config.db_path:
            self._save_program(program)

        self._update_best_program(program)

        score = self._safe_score(program)
        if score is not None:
            if self.best_score is None or score > self.best_score:
                improvement = score - self.best_score if self.best_score is not None else float("inf")
                self.best_score = score
                self.best_program_id = program.id
                self.last_improvement_iteration = iteration if iteration is not None else (program.iteration_found if program.iteration_found is not None else self.last_iteration)
                self.last_improvement_score = score
                self.stagnation_counter = 0
            else:
                self.stagnation_counter += 1

            if len(self.score_history) < 100:
                self.score_history.append(score)
            else:
                self.score_history.pop(0)

        parent_id = program.parent_id
        if parent_id:
            self.parent_usage_counts[parent_id] = self.parent_usage_counts.get(parent_id, 0) + 1

        logger.debug(f"Added program {program.id} to the evolve database")
        return program.id

    def _select_context(
        self,
        parent: EvolvedProgram,
        num_context_programs: Optional[int],
        scored: List[Tuple[float, EvolvedProgram]],
    ) -> List[EvolvedProgram]:
        limit = num_context_programs if num_context_programs is not None and num_context_programs > 0 else 0
        context: List[EvolvedProgram] = []
        seen_ids = set()

        def add_candidate(candidate: Optional[EvolvedProgram]) -> None:
            if candidate is None:
                return
            if candidate.id in seen_ids:
                return
            seen_ids.add(candidate.id)
            context.append(candidate)

        if scored:
            add_candidate(scored[0][1])  # best
            add_candidate(scored[-1][1])  # worst

        middle = [
            candidate
            for score_value, candidate in scored
            if candidate.id != parent.id and candidate.id not in seen_ids
        ]
        if middle and limit > len(context):
            k = min(limit - len(context), len(middle))
            if k > 0:
                for candidate in self.rng.sample(middle, k):
                    add_candidate(candidate)

        if len(context) < limit:
            pool = [
                candidate
                for candidate in self.programs.values()
                if candidate.id != parent.id and candidate.id not in seen_ids
            ]
            if pool:
                need = limit - len(context)
                if len(pool) <= need:
                    for candidate in pool:
                        add_candidate(candidate)
                else:
                    for candidate in self.rng.sample(pool, need):
                        add_candidate(candidate)

        return context[:limit]

    def sample(self, num_context_programs: Optional[int] = 4, **kwargs) -> Tuple[Dict[str, EvolvedProgram], Dict[str, List[EvolvedProgram]]]:
        candidates = list(self.programs.values())
        if not candidates:
            raise ValueError("No candidates available for sampling")

        scored: List[Tuple[float, EvolvedProgram]] = []
        for candidate in candidates:
            score_value = self._safe_score(candidate)
            if score_value is not None:
                scored.append((score_value, candidate))

        if not scored:
            parent = self.rng.choice(candidates)
            parent_dict = {"": parent}
            context_programs_dict = {"": []}
            return parent_dict, context_programs_dict

        scored.sort(key=lambda item: item[0], reverse=True)
        current_best_score = scored[0][0]
        current_best = scored[0][1]

        iteration = kwargs.get("iteration") or self.last_iteration or 0
        iterations_since_improvement = 0 if self.last_improvement_iteration is None else max(0, iteration - self.last_improvement_iteration)
        should_explore = self.stagnation_counter >= 2 or iterations_since_improvement >= 5

        if should_explore:
            parent_label = self.DIVERGE_LABEL
            if len(scored) >= 4:
                median_score = scored[len(scored) // 2][0]
                pool = [candidate for score_value, candidate in scored if score_value < median_score]
                if pool:
                    parent = self.rng.choice(pool)
                else:
                    parent = self.rng.choice(scored[-2:])[1]
            else:
                parent = self.rng.choice(scored)[1]

            self.last_parent_id = parent.id
            context_programs_dict = {"": []}
            parent_dict = {parent_label: parent}
            return parent_dict, context_programs_dict

        parent_label = ""
        top_count = min(3, len(scored))
        top_pool = [candidate for score_value, candidate in scored[:top_count]]
        choices = [candidate for candidate in top_pool if candidate.id != self.last_parent_id]
        if not choices:
            choices = top_pool
        parent = self.rng.choice(choices)
        self.last_parent_id = parent.id

        context = self._select_context(parent, num_context_programs, scored)
        parent_dict = {"": parent}
        context_programs_dict = {"": context}
        return parent_dict, context_programs_dict


# EVOLVE-BLOCK-END