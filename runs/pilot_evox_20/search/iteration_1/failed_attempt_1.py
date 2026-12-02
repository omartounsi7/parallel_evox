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
    """Adaptive search database that balances exploration and exploitation."""

    def __init__(self, name: str, config: DatabaseConfig):
        super().__init__(name, config)
        self.initial_program = None
        self.best_program = None
        self.best_score = float("-inf")
        self.best_iteration: Optional[int] = None
        self.score_history: List[Tuple[int, str, float]] = []
        self.last_iteration: int = 0
        self.last_meaningful_best_score: Optional[float] = None
        self.last_meaningful_improvement_iteration: Optional[int] = None
        self._parent_counts: Dict[str, int] = {}
        self._context_counts: Dict[str, int] = {}
        self._last_parent_id: Optional[str] = None
        self._last_context_ids: Tuple[str, ...] = ()

    def _safe_float(self, value: Any) -> float:
        try:
            if isinstance(value, bool):
                return float("-inf")
            if isinstance(value, (int, float)):
                return float(value)
        except Exception:
            return float("-inf")
        return float("-inf")

    def _score(self, program: EvolvedProgram) -> float:
        metrics = getattr(program, "metrics", None)
        if not isinstance(metrics, dict):
            return float("-inf")
        return self._safe_float(metrics.get("combined_score"))

    def _meaningful_threshold(self, best_score: float) -> float:
        if best_score is None or best_score == float("-inf"):
            return 0.01
        return max(0.01, 0.01 * abs(best_score))

    def _record_score(self, program: EvolvedProgram, iteration: Optional[int]) -> None:
        score = self._score(program)
        iter_val = iteration if iteration is not None else getattr(program, "iteration_found", None)
        if iter_val is None:
            iter_val = self.last_iteration
        try:
            iter_val = int(iter_val)
        except Exception:
            iter_val = self.last_iteration
        self.score_history.append((iter_val, program.id, score))
        if len(self.score_history) > 50:
            self.score_history = self.score_history[-50:]

    def _is_stagnant(self) -> bool:
        if self.best_program is None or self.best_score == float("-inf"):
            return False
        if self.last_meaningful_best_score is not None:
            if self.best_score > self.last_meaningful_best_score + 1e-9:
                return False
        if self.last_meaningful_improvement_iteration is None:
            return True
        last_iter = self.last_meaningful_improvement_iteration or 0
        return (self.last_iteration or 0) - last_iter >= 2

    def add(self, program: EvolvedProgram, iteration: Optional[int] = None, **kwargs: Any) -> str:
        if iteration == 0 or getattr(program, "iteration_found", None) == 0:
            self.initial_program = program

        self.programs[program.id] = program

        iter_val = iteration if iteration is not None else getattr(program, "iteration_found", None)
        if iter_val is not None:
            try:
                self.last_iteration = max(self.last_iteration, int(iter_val))
            except Exception:
                pass

        self._record_score(program, iteration)

        score = self._score(program)
        improved = False
        if self.best_program is None or score > self.best_score:
            previous_best = self.best_score if self.best_program is not None else 0.0
            improvement = score - previous_best
            threshold = self._meaningful_threshold(self.best_score) if self.best_program is not None else 0.01
            if self.best_program is not None and improvement > threshold:
                self.last_meaningful_best_score = score
                self.last_meaningful_improvement_iteration = iter_val if iter_val is not None else self.last_iteration
            self.best_score = score
            self.best_program = program
            self.best_iteration = iter_val if iter_val is not None else self.last_iteration
            improved = True

        parent_id = getattr(program, "parent_id", None)
        if parent_id:
            self._parent_counts[parent_id] = self._parent_counts.get(parent_id, 0) + 1
        context_ids = getattr(program, "other_context_ids", None) or []
        if context_ids:
            for cid in context_ids:
                self._context_counts[cid] = self._context_counts.get(cid, 0) + 1

        if self.config.db_path:
            self._save_program(program)

        self._update_best_program(program)

        logger.debug(f"Added program {program.id} to the evolve database")
        return program.id

    def _select_context(self, parent: EvolvedProgram, num_context_programs: Optional[int]) -> List[EvolvedProgram]:
        if not num_context_programs:
            return []
        candidates = [p for p in self.programs.values() if p.id != parent.id and self._score(p) > float("-inf")]
        if not candidates:
            return []
        context: List[EvolvedProgram] = []
        seen = {parent.id}
        # Add best non-parent context.
        best = max(candidates, key=lambda p: self._score(p))
        if best.id not in seen:
            context.append(best)
            seen.add(best.id)
        # Add a few top scorers for complementary views.
        top = sorted(candidates, key=lambda p: self._score(p), reverse=True)[: max(2, min(3, num_context_programs))]
        for p in top:
            if p.id in seen:
                continue
            context.append(p)
            seen.add(p.id)
            if len(context) >= num_context_programs:
                break
        # Add a recent context if available.
        if len(context) < (num_context_programs or 0):
            recent = sorted(self.score_history, key=lambda x: x[0])[-1][1] if self.score_history else None
            if recent:
                p = self.programs.get(recent)
                if p and p.id not in seen and p.id != parent.id:
                    context.append(p)
                    seen.add(p.id)
        # Fill with random diverse contexts.
        if len(context) < (num_context_programs or 0):
            pool = [p for p in candidates if p.id not in seen]
            if pool:
                take = min(len(pool), (num_context_programs or 0) - len(context))
                chosen = self.rng.sample(pool, take)
                context.extend(chosen)
        return context[: (num_context_programs or 0)]

    def sample(self, num_context_programs: Optional[int] = 4, **kwargs) -> Tuple[Dict[str, EvolvedProgram], Dict[str, List[EvolvedProgram]]]:
        candidates = [p for p in self.programs.values() if self._score(p) > float("-inf")]
        if not candidates:
            raise ValueError("No candidates available for sampling")

        best = max(candidates, key=lambda p: self._score(p))
        stagnant = self._is_stagnant()

        if stagnant:
            parent_label = self.DIVERGE_LABEL
            top = sorted(candidates, key=lambda p: self._score(p), reverse=True)[:3]
            pool = [p for p in top if p.id != self._last_parent_id] or top
            parent = self.rng.choice(pool)
        else:
            parent_label = self.REFINE_LABEL
            parent = best

        self._last_parent_id = parent.id

        if parent_label in (self.DIVERGE_LABEL, self.REFINE_LABEL):
            context: List[EvolvedProgram] = []
        else:
            context = self._select_context(parent, num_context_programs)

        parent_dict: Dict[str, EvolvedProgram] = {parent_label: parent}
        context_programs_dict: Dict[str, List[EvolvedProgram]] = {"": context}
        self._last_context_ids = tuple(p.id for p in context)

        return parent_dict, context_programs_dict