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
    """Adaptive database that exploits strong programs and explores diverse contexts."""

    def __init__(self, name: str, config: DatabaseConfig):
        super().__init__(name, config)
        self.initial_program = None
        self.best_score = float("-inf")
        self.best_program = None
        self.score_history: List[Tuple[int, float, str]] = []
        self.last_iteration: Optional[int] = None
        self.consecutive_no_improvement = 0
        self.last_parent_id: Optional[str] = None
        self.last_context_ids: List[str] = []

    def _get_score(self, program: EvolvedProgram) -> float:
        metrics = getattr(program, "metrics", None)
        if not isinstance(metrics, dict):
            return float("-inf")
        value = metrics.get("combined_score")
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return float("-inf")
        return float(value)

    def add(self, program: EvolvedProgram, iteration: Optional[int] = None, **kwargs) -> str:
        if iteration is None:
            iteration = program.iteration_found
        if iteration == 0 or program.iteration_found == 0:
            self.initial_program = program
        self.programs[program.id] = program
        if iteration is not None:
            self.last_iteration = iteration if self.last_iteration is None else max(self.last_iteration, iteration)
        if self.config.db_path:
            self._save_program(program)
        self._update_best_program(program)
        score = self._get_score(program)
        iter_id = iteration if iteration is not None else (program.iteration_found or 0)
        self.score_history.append((iter_id, score, program.id))
        if score > self.best_score:
            self.best_score = score
            self.best_program = program
            self.consecutive_no_improvement = 0
        else:
            self.consecutive_no_improvement += 1
        logger.debug(f"Added program {program.id} to the evolve database")
        return program.id

    def sample(
        self, num_context_programs: Optional[int] = 4, **kwargs
    ) -> Tuple[Dict[str, EvolvedProgram], Dict[str, List[EvolvedProgram]]]:
        candidates = list(self.programs.values())
        if len(candidates) == 0:
            raise ValueError("No candidates available for sampling")

        scored: List[Tuple[float, EvolvedProgram]] = []
        for p in candidates:
            s = self._get_score(p)
            if s > float("-inf"):
                scored.append((s, p))
        if not scored:
            parent = self.rng.choice(candidates)
            return {"": parent}, {"": []}

        scored.sort(key=lambda x: (-x[0], getattr(x[1], "iteration_found", 0) or 0, x[1].id))
        best_score, best_prog = scored[0]

        label = ""
        if self.consecutive_no_improvement >= 2:
            label = self.DIVERGE_LABEL
        elif self.consecutive_no_improvement == 1:
            label = self.REFINE_LABEL

        if label:
            parent = best_prog
            parent_dict = {label: parent}
            context_programs_dict = {}
            self.last_parent_id = parent.id
            return parent_dict, context_programs_dict

        parent = best_prog
        if self.last_parent_id == parent.id and len(scored) > 1:
            parent = scored[1][1]

        parent_dict = {"": parent}

        context: List[EvolvedProgram] = []
        pool = [p for s, p in scored if p.id != parent.id]
        pool.sort(key=lambda p: (-self._get_score(p), getattr(p, "iteration_found", 0) or 0, p.id))
        num_ctx = num_context_programs or 0
        context = pool[:num_ctx]
        if len(context) < num_ctx:
            context_ids = {p.id for p in context}
            remaining = [p for p in candidates if p.id != parent.id and p.id not in context_ids]
            self.rng.shuffle(remaining)
            context.extend(remaining[: num_ctx - len(context)])

        context_ids_list = [p.id for p in context]
        if context_ids_list == self.last_context_ids:
            if len(context) > 1:
                context = context[1:] + context[:1]
                context_ids_list = [p.id for p in context]
            else:
                self.rng.shuffle(context)
                context_ids_list = [p.id for p in context]

        context_programs_dict = {"": context}
        self.last_parent_id = parent.id
        self.last_context_ids = context_ids_list
        return parent_dict, context_programs_dict


# EVOLVE-BLOCK-END