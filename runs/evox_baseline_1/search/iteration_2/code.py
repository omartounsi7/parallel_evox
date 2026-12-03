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
        self.last_best_score: Optional[float] = None
        self.best_score_history: List[float] = []
        self.stagnation_counter: int = 0
        self.parent_usage: Dict[str, int] = {}
        self.context_usage: Dict[str, int] = {}
        self.last_parent_id: Optional[str] = None
        self.last_context_ids: Tuple[str, ...] = ()

    def add(self, program: EvolvedProgram, iteration: Optional[int] = None, **kwargs) -> str:
        if iteration == 0 or program.iteration_found == 0:
            self.initial_program = program

        self.programs[program.id] = program

        if iteration is not None:
            self.last_iteration = max(self.last_iteration, iteration)

        if self.config.db_path:
            self._save_program(program)

        self._update_best_program(program)

        score = None
        raw_score = program.metrics.get("combined_score") if program.metrics else None
        if isinstance(raw_score, (int, float)):
            score = float(raw_score)

        if score is not None:
            if self.last_best_score is None:
                self.last_best_score = score
                self.best_score_history.append(score)
                self.stagnation_counter = 0
            elif score > self.last_best_score:
                improvement = score - self.last_best_score
                self.best_score_history.append(score)
                self.last_best_score = score
                meaningful = improvement > max(0.01, abs(self.last_best_score) * 0.01)
                self.stagnation_counter = 0 if meaningful else self.stagnation_counter + 1
            else:
                self.stagnation_counter += 1

        if program.parent_id:
            self.parent_usage[program.parent_id] = self.parent_usage.get(program.parent_id, 0) + 1
            self.last_parent_id = program.parent_id

        for cid in program.other_context_ids or []:
            self.context_usage[cid] = self.context_usage.get(cid, 0) + 1
            if self.last_context_ids:
                if cid not in self.last_context_ids:
                    self.last_context_ids = self.last_context_ids + (cid,)
            else:
                self.last_context_ids = (cid,)

        logger.debug(f"Added program {program.id} to the evolve database")
        return program.id

    def sample(self, num_context_programs: Optional[int] = 4, **kwargs) -> Tuple[Dict[str, EvolvedProgram], Dict[str, List[EvolvedProgram]]]:
        candidates = list(self.programs.values())
        if len(candidates) == 0:
            raise ValueError("No candidates available for sampling")

        scored = []
        for p in candidates:
            raw = p.metrics.get("combined_score") if p.metrics else None
            if isinstance(raw, (int, float)):
                scored.append((float(raw), p))
            else:
                scored.append((float("-inf"), p))
        scored.sort(key=lambda x: x[0], reverse=True)
        best_score, best_program = scored[0]
        current_best = self.last_best_score if self.last_best_score is not None else best_score

        parent = best_program
        parent_label = ""
        if self.stagnation_counter > 0:
            top_pool = []
            for _, p in scored[:3]:
                if p.id not in [x.id for x in top_pool]:
                    top_pool.append(p)
            pool = [p for p in top_pool if p.id != self.last_parent_id] or top_pool
            parent = self.rng.choice(pool)
            parent_score = parent.metrics.get("combined_score") if parent.metrics else float("-inf")
            if isinstance(parent_score, (int, float)) and float(parent_score) > current_best * 0.95:
                parent_label = self.REFINE_LABEL
            else:
                parent_label = self.DIVERGE_LABEL
        else:
            parent = best_program
            if self.last_parent_id == parent.id and len(scored) > 1:
                alt = None
                for _, p in scored[1:]:
                    if p.id != parent.id and p.id != self.last_parent_id:
                        alt = p
                        break
                if alt is not None:
                    parent = alt
            parent_label = ""

        context = []
        def add_context(p: EvolvedProgram) -> None:
            if p.id in [c.id for c in context]:
                return
            context.append(p)

        add_context(best_program)
        if len(scored) > 1:
            add_context(scored[1][1])
        if len(scored) > 2:
            add_context(scored[len(scored) // 2][1])
        add_context(scored[-1][1])

        max_ctx = num_context_programs or 4
        context = context[:max_ctx]
        context = [p for p in context if p.id != parent.id]
        context = context[:max_ctx]

        parent_dict = {parent_label: parent}
        context_programs_dict = {"": context}

        return parent_dict, context_programs_dict
# EVOLVE-BLOCK-END