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
    """Adaptive database that focuses on the best-known programs while retaining exploratory context."""

    def __init__(self, name: str, config: DatabaseConfig):
        super().__init__(name, config)
        self.initial_program = None
        self.initial_score = float("-inf")
        self.best_score = float("-inf")
        self.best_score_history: List[float] = []
        self.parent_usage: Dict[str, int] = {}
        self.context_usage: Dict[str, int] = {}
        self.label_usage: Dict[str, int] = {}
        self.last_parent_id: Optional[str] = None
        self.last_context_ids: List[str] = []
        self._no_improvement_streak = 0

    def _numeric_score(self, program: EvolvedProgram) -> Optional[float]:
        metrics = getattr(program, "metrics", None) or {}
        if not isinstance(metrics, dict):
            return None
        value = metrics.get("combined_score")
        if isinstance(value, bool):
            return None
        if isinstance(value, (int, float)):
            return float(value)
        numeric_values = []
        for v in metrics.values():
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                numeric_values.append(float(v))
        if numeric_values:
            return sum(numeric_values) / len(numeric_values)
        return None

    def add(self, program: EvolvedProgram, iteration: Optional[int] = None, **kwargs) -> str:
        if iteration == 0 or program.iteration_found == 0:
            self.initial_program = program
            score = self._numeric_score(program)
            if score is not None:
                self.initial_score = max(self.initial_score, score)

        self.programs[program.id] = program

        if iteration is not None:
            self.last_iteration = max(getattr(self, "last_iteration", -1), iteration)

        if self.config.db_path:
            self._save_program(program)

        self._update_best_program(program)

        score = self._numeric_score(program)
        if score is not None:
            if score > self.best_score:
                self.best_score = score
            self.best_score_history.append(score)
            improvement = score - self.initial_score if self.initial_score != float("-inf") else 0.0
            if improvement > 0.01 or improvement > 0.005:
                self._no_improvement_streak = 0
            else:
                self._no_improvement_streak += 1

        parent_id = getattr(program, "parent_id", None)
        if parent_id:
            self.parent_usage[parent_id] = self.parent_usage.get(parent_id, 0) + 1

        context_ids = getattr(program, "other_context_ids", None) or []
        if isinstance(context_ids, list):
            for cid in context_ids:
                self.context_usage[cid] = self.context_usage.get(cid, 0) + 1
        self.last_parent_id = parent_id

        parent_info = getattr(program, "parent_info", None) or ("", "")
        label = parent_info[0] if parent_info else ""
        if label:
            self.label_usage[label] = self.label_usage.get(label, 0) + 1

        logger.debug(f"Added program {program.id} to the evolve database")
        return program.id

    def sample(self, num_context_programs: Optional[int] = 4, **kwargs) -> Tuple[Dict[str, EvolvedProgram], Dict[str, List[EvolvedProgram]]]:
        candidates = list(self.programs.values())
        if len(candidates) == 0:
            raise ValueError("No candidates available for sampling")

        scored = []
        for p in candidates:
            s = self._numeric_score(p)
            if s is not None:
                scored.append((s, p))
        if not scored:
            scored = [(0.0, p) for p in candidates]
        scored.sort(key=lambda x: (-x[0], x[1].iteration_found if hasattr(x[1], "iteration_found") else 0))
        best_score, best = scored[0]
        initial = getattr(self, "initial_score", float("-inf"))
        if initial is None or initial == float("-inf") or initial <= 0:
            initial = best_score
        stagnant = initial > 0 and (best_score - initial) < 0.005

        top_threshold = best_score - 0.02
        top_programs = [p for s, p in scored if s >= top_threshold]
        if len(top_programs) > 1:
            parent = self.rng.choice(top_programs)
        else:
            parent = best
        parent_label = self.REFINE_LABEL if stagnant else ""
        parent_dict = {parent_label: parent}

        context_size = int(num_context_programs) if num_context_programs else 3
        context: List[EvolvedProgram] = []
        context_ids = set()

        top_alternatives = [p for s, p in scored if p.id != parent.id and s >= top_threshold]
        top_alternatives.sort(key=lambda p: -(self._numeric_score(p) or 0.0))
        for p in top_alternatives:
            if len(context) >= context_size:
                break
            if p.id not in context_ids:
                context.append(p)
                context_ids.add(p.id)

        if len(context) < context_size:
            remaining = [p for s, p in scored if p.id != parent.id and p.id not in context_ids]
            if remaining:
                scores = [(self._numeric_score(p) or 0.0, p) for p in remaining]
                median = sorted(s for s, p in scores)[len(scores) // 2]
                mid = min(remaining, key=lambda p: abs((self._numeric_score(p) or 0.0) - median))
                if mid.id not in context_ids:
                    context.append(mid)
                    context_ids.add(mid.id)

        if len(context) < context_size:
            pool = [p for s, p in scored if p.id != parent.id and p.id not in context_ids]
            if pool:
                self.rng.shuffle(pool)
                for p in pool[: context_size - len(context)]:
                    if p.id not in context_ids:
                        context.append(p)
                        context_ids.add(p.id)

        context = context[:context_size]
        self.rng.shuffle(context)
        context_dict = {"": context}

        return parent_dict, context_dict


# EVOLVE-BLOCK-END