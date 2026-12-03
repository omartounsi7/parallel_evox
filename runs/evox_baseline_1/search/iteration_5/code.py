# EVOLVE-BLOCK-START
import logging
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple, Any

from skydiscover.optimize.config import DatabaseConfig
from skydiscover.optimize.search.base_database import Program, ProgramDatabase

logger = logging.getLogger(__name__)


@dataclass
class EvolvedProgram(Program):
    """Program for the evolved database."""


class EvolvedProgramDatabase(ProgramDatabase):
    """Adaptive parent/context selection for plateaued evolution."""

    def __init__(self, name: str, config: DatabaseConfig):
        super().__init__(name, config)
        self.initial_program = None
        self.last_iteration = None
        self.best_score = None
        self.best_program_id = None
        self.iteration_since_best_improvement = 0
        self.last_parent_id = None
        self.last_context_ids: List[str] = []
        self.parent_usage_counts: Dict[str, int] = {}
        self.context_usage_counts: Dict[str, int] = {}
        self.stagnation_threshold = 2
        self.improvement_threshold = 0.01

    def _numeric_score(self, program: EvolvedProgram) -> Optional[float]:
        metrics = getattr(program, "metrics", None)
        if not isinstance(metrics, dict):
            return None
        value = metrics.get("combined_score")
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return None
        return float(value)

    def add(self, program: EvolvedProgram, iteration: Optional[int] = None, **kwargs: Any) -> str:
        if iteration == 0 or (program.iteration_found is not None and program.iteration_found == 0):
            self.initial_program = program

        self.programs[program.id] = program

        if iteration is not None:
            self.last_iteration = iteration if self.last_iteration is None else max(self.last_iteration, iteration)

        if self.config.db_path:
            self._save_program(program)

        self._update_best_program(program)

        score = self._numeric_score(program)
        if score is not None:
            old_best = self.best_score
            if old_best is None or score > old_best:
                improvement = score - old_best if old_best is not None else float("inf")
                meaningful = True if old_best is None else (improvement > self.improvement_threshold or improvement > abs(old_best) * 0.01)
                if meaningful:
                    self.iteration_since_best_improvement = 0
                else:
                    self.iteration_since_best_improvement += 1
                self.best_score = score
                self.best_program_id = program.id
            else:
                self.iteration_since_best_improvement += 1

        if program.parent_id is not None:
            self.parent_usage_counts[program.parent_id] = self.parent_usage_counts.get(program.parent_id, 0) + 1
        for context_id in program.other_context_ids or []:
            self.context_usage_counts[context_id] = self.context_usage_counts.get(context_id, 0) + 1
        self.last_parent_id = program.parent_id
        self.last_context_ids = list(program.other_context_ids or [])

        logger.debug(f"Added program {program.id} to the evolve database")
        return program.id

    def _make_context(self, parent: EvolvedProgram, pool: List[EvolvedProgram], num_context_programs: Optional[int]) -> List[EvolvedProgram]:
        target = 4 if num_context_programs is None else num_context_programs
        context: List[EvolvedProgram] = []
        if target <= 0:
            return context

        scored_sorted = sorted(
            ((self._numeric_score(p), p) for p in pool if self._numeric_score(p) is not None),
            key=lambda x: x[0],
            reverse=True,
        )
        seen_ids = set()
        if scored_sorted:
            _, top_program = scored_sorted[0]
            if top_program.id != parent.id:
                context.append(top_program)
                seen_ids.add(top_program.id)

        remaining = [p for _, p in scored_sorted if p.id != parent.id and p.id not in seen_ids]
        self.rng.shuffle(remaining)
        for p in remaining:
            if len(context) >= target:
                break
            context.append(p)
            seen_ids.add(p.id)

        return context[:target]

    def sample(self, num_context_programs: Optional[int] = 4, **kwargs) -> Tuple[Dict[str, EvolvedProgram], Dict[str, List[EvolvedProgram]]]:
        candidates = list(self.programs.values())
        if len(candidates) == 0:
            raise ValueError("No candidates available for sampling")

        scored = []
        for program in candidates:
            score = self._numeric_score(program)
            if score is not None:
                scored.append((score, program))
        pool = [program for _, program in scored] if scored else candidates

        stagnation = self.iteration_since_best_improvement >= self.stagnation_threshold

        if stagnation:
            parent_label = self.DIVERGE_LABEL
            scored_sorted = sorted(
                ((self._numeric_score(p), p) for p in pool if self._numeric_score(p) is not None),
                key=lambda x: x[0],
                reverse=True,
            )
            top = [p for _, p in scored_sorted[:3]] if len(scored_sorted) >= 3 else [p for _, p in scored_sorted]
            choices = [p for p in top if p.id != self.last_parent_id] or top
            parent = self.rng.choice(choices) if choices else self.rng.choice(pool)
            context: List[EvolvedProgram] = []
        else:
            parent_label = ""
            scored_sorted = sorted(
                ((self._numeric_score(p), p) for p in pool if self._numeric_score(p) is not None),
                key=lambda x: x[0],
                reverse=True,
            )
            if not scored_sorted:
                parent = self.rng.choice(pool)
                context = []
            else:
                top = [p for _, p in scored_sorted[:5]]
                choices = [p for p in top if p.id != self.last_parent_id] or top
                parent = self.rng.choice(choices)
                context = self._make_context(parent, pool, num_context_programs)

        parent_dict = {parent_label: parent}
        context_programs_dict = {"": context}
        return parent_dict, context_programs_dict
# EVOLVE-BLOCK-END