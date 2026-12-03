"""
Parallel EvoX (parallel_evox addition): K search strategies deployed at once.

Used instead of CoEvolutionController when search.num_strategies > 1; with 1, route.py builds
CoEvolutionController itself, so the k = 1 code path is skydiscover's, untouched. The design is
docs/parallel-evox-plan.md (P1 to P12). What this class changes, and only that:

- **The pool** (P2): ``self.database`` becomes a ``PortfolioDatabase`` around the runner's
  initial strategy, before the first iteration. Every child goes to every active strategy.
- **Scheduling** (P4): the strategies take turns (round-robin). A new strategy simply joins the
  turns: its first W passes are its warm-up, during which it is not judged, but it is not
  served before the others (an exclusive warm-up starved the other slots, see scheduler.py).
- **Sequential start** (P5): the initial strategy runs alone for its warm-up; then one empty
  slot is filled at a time, each new strategy finishing its warm-up before the next is written.
- **Judging** (P6, P7): each strategy has its own ``StrategyJudge``; a stagnated strategy is
  replaced in its slot, and its archive entry gets its J, from its own children.
- **The strategy prompt** (P8): it also shows the other active strategies, and asks for a
  strategy that complements them.
- **Failures** (P9): a failed write keeps the old strategy (W more passes) or leaves the slot
  empty (W passes); a strategy whose ``sample`` or ``add`` raises gives its slot back to the
  strategy it replaced, or leaves it empty.

Everything else is EvoX's own: the solution iteration (``_run_iteration``), the strategy writer
(``search_controller``, its prompt, its validation, its 3 attempts), the archive, the variation
operator labels, the files under ``search/``. Strategies are written while the run waits, one
at a time, at most one per pass (P11), never on the run's last iteration. While a slot is
empty, it is filled once no strategy is in warm-up, and no strategy is replaced; once all K
are filled, a stagnated strategy is replaced at once, so that about one strategy is written
per W iterations, as with K = 1.
"""

import json
import logging
import os
import tempfile
import uuid
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional, Union

from skydiscover.optimize.search.base_database import Program, ProgramDatabase
from skydiscover.optimize.search.default_discovery_controller import DiscoveryControllerInput
from skydiscover.optimize.search.evox.controller import CoEvolutionController
from skydiscover.optimize.search.evox.database.portfolio_database import (
    PARENT_STRATEGY_ID,
    PortfolioDatabase,
    copy_for,
)
from skydiscover.optimize.search.evox.utils.coevolve_logging import (
    handle_generation_failure,
    log_search_algorithm_generated,
    make_json_serializable,
    update_saved_search_algorithm_score,
)
from skydiscover.optimize.search.evox.utils.scheduler import RoundRobin, new_scheduler
from skydiscover.optimize.search.evox.utils.strategy_judge import StrategyJudge
from skydiscover.optimize.search.registry import get_program
from skydiscover.optimize.search.utils.discovery_utils import (
    SerializableResult,
    load_database_from_file,
)

logger = logging.getLogger(__name__)

LOG_PREFIX = "[PARALLEL EVOX]"
# The run folder's file of passes and strategy events (plan P12)
PORTFOLIO_LOG = "portfolio.jsonl"


@dataclass
class Written:
    """A strategy just written and loaded, not yet deployed."""

    strategy_id: str
    database: ProgramDatabase
    code: str
    result: SerializableResult
    number: int


@dataclass
class Previous:
    """What a slot held before its current strategy: brought back if that strategy fails (P9)."""

    strategy_id: str
    database: ProgramDatabase
    code: str


class ParallelCoEvolutionController(CoEvolutionController):
    """Co-evolves solutions with K search strategies active at once over one shared pool."""

    def __init__(self, controller_input: DiscoveryControllerInput):
        super().__init__(controller_input)
        self.num_strategies: int = controller_input.config.search.num_strategies
        self.scheduler_name: str = controller_input.config.search.scheduler
        # Set up when the run starts, once W is known
        self.scheduler: Optional[RoundRobin] = None
        self.judges: Dict[str, StrategyJudge] = {}
        # Each active strategy's EvoX result, archived with its score when it retires (P7);
        # None for the initial strategy and for a strategy brought back after a failure
        self.pending: Dict[str, Optional[SerializableResult]] = {}
        # Each written strategy's search-output number (search/iteration_N), by its id
        self.numbers: Dict[str, int] = {}
        # What each active strategy replaced, if anything (P9)
        self.previous: Dict[str, Previous] = {}
        # The initial strategy's id, and whether it has an archive entry yet
        self.initial_id: str = ""
        self.initial_archived: bool = False
        # The first iteration at which an empty slot may be filled again, after a failed write
        self.next_fill: int = 0
        # portfolio.jsonl, beside the run's search/ folder (P12)
        self.log_path: str = os.path.join(os.path.dirname(self.search_outputs_dir), PORTFOLIO_LOG)

    # ------------------------------------------------------------------
    # The run
    # ------------------------------------------------------------------

    @property
    def portfolio(self) -> PortfolioDatabase:
        assert isinstance(self.database, PortfolioDatabase)
        return self.database

    async def run_discovery(
        self,
        start_iteration: int,
        max_iterations: int,
        checkpoint_callback: Optional[Callable[[int], None]] = None,
        post_process_result: Optional[bool] = True,
        retry_times: Optional[int] = 3,
    ) -> Optional[Union[Program, SerializableResult]]:
        """Run co-evolution with K strategies over one pool (EvoX's loop, per strategy).
        retry_times is unused: EvoX's loop always gives an iteration 3 attempts."""
        self.total_solution_iterations = start_iteration + max_iterations
        self._max_solution_iterations = max_iterations
        if self._switch_interval is None:
            self._switch_interval = max(1, int(max_iterations * self.DEFAULT_SWITCH_RATIO))
        if self.database.is_multiobjective_enabled():
            raise ValueError("search.num_strategies > 1 does not support multiobjective mode")

        self.start_db_stats = self.database.get_statistics(
            improvement_threshold=self.DEFAULT_IMPROVEMENT_THRESHOLD
        )
        await self._check_meta_llm_availability()
        await self._generate_variation_operators()  # labels on the initial strategy
        self._start_portfolio(start_iteration)

        iteration = start_iteration
        while iteration < self.total_solution_iterations:
            if self.shutdown_event.is_set():
                logger.info("Shutdown requested")
                break
            try:
                best_before = self._get_best_score()
                self.portfolio.pass_sampler = None
                result = await self._run_iteration(iteration, retry_times=3)
                attempts_used = getattr(result, "attempts_used", 1)
                sampler = self.portfolio.pass_sampler

                if result.error:
                    logger.warning(
                        f"Iteration {iteration} failed (used {attempts_used} attempts): "
                        f"{result.error}"
                    )
                    # The strategy failed before a prompt existed (its sample() raised): as
                    # EvoX does, bring back what it replaced and repeat the iteration (P9)
                    if result.prompt is None and sampler is not None and sampler != self.initial_id:
                        self._restore_slot(sampler, iteration, f"its sample failed: {result.error}")
                        continue
                    child_score = None
                else:
                    self._process_iteration_result(result, iteration, checkpoint_callback)
                    child_score = self._score_of(result)

                record = False
                if sampler is not None and sampler in self.judges:
                    record = self.judges[sampler].record_pass(child_score, best_before)
                self._log_pass(iteration, attempts_used, sampler, result, best_before, record)
                for strategy_id, program_id, error in self.portfolio.take_slot_errors():
                    if strategy_id != self.initial_id:
                        self._restore_slot(strategy_id, iteration, f"its add failed: {error}")

                iteration += attempts_used
                if iteration < self.total_solution_iterations:
                    try:
                        await self._manage_slots(iteration - attempts_used)
                    except Exception as e:  # meta-evolution must not kill the run, as in EvoX
                        logger.warning(
                            "%s Strategy writing failed (%s); continuing.",
                            LOG_PREFIX,
                            e,
                            exc_info=True,
                        )
                        self._meta_evolution_failures += 1

            except Exception as e:
                logger.error(f"Error in iteration {iteration}: {e}", exc_info=True)
                iteration += 1

        await self._archive_active_strategies()
        self._log("end", iteration, strategies=self._log_summaries())
        logger.info(f"[SOLUTION EVOLUTION] Evolution completed: {self.database.name}")
        if self._meta_evolution_failures:
            logger.warning(
                "Meta-search evolution failed %d time(s) during this run.",
                self._meta_evolution_failures,
            )
        return self.database.get_best_program()

    def _start_portfolio(self, start_iteration: int) -> None:
        """Turn the runner's initial strategy into a portfolio of one, with its judge."""
        assert self._switch_interval is not None
        self.scheduler = new_scheduler(
            self.scheduler_name, warm_up=self._switch_interval, exclusive=False
        )
        self.initial_id = str(uuid.uuid4())
        initial_db = self.database
        self.database = PortfolioDatabase.around(
            initial_db, self.initial_id, self._search_initial_code, self.scheduler.choose
        )
        if self.evaluator.llm_judge:
            self.evaluator.llm_judge.database = self.database
        self.judges[self.initial_id] = self._new_judge(start_iteration)
        self.pending[self.initial_id] = None
        self.next_fill = start_iteration
        self._log(
            "start",
            start_iteration,
            strategy_id=self.initial_id,
            num_strategies=self.num_strategies,
            scheduler=self.scheduler_name,
            window=self._switch_interval,
            threshold=self.DEFAULT_IMPROVEMENT_THRESHOLD,
        )
        logger.info(
            "%s %d strategies, scheduler %s, W = %d: the initial strategy starts alone",
            LOG_PREFIX,
            self.num_strategies,
            self.scheduler_name,
            self._switch_interval,
        )

    def _new_judge(self, start_iteration: int) -> StrategyJudge:
        assert self._switch_interval is not None
        return StrategyJudge(
            window=self._switch_interval,
            threshold=self.DEFAULT_IMPROVEMENT_THRESHOLD,
            best_start=self._get_best_score(),
            start_iteration=start_iteration,
        )

    def _score_of(self, result: SerializableResult) -> float:
        """A stored child's score, read as _get_best_score reads the best program's."""
        metrics = (result.child_program_dict or {}).get("metrics") or {}
        score = metrics.get("combined_score")
        return float(score) if isinstance(score, (int, float)) else 0.0

    # ------------------------------------------------------------------
    # Slots: filling, replacing, restoring
    # ------------------------------------------------------------------

    async def _manage_slots(self, solution_iter: int) -> None:
        """After a pass: fill an empty slot (P5), or, once every slot is filled, replace a
        stagnated strategy (P6); at most one strategy written per pass. A slot is filled only
        once no strategy is in warm-up, so that new strategies arrive one at a time."""
        assert self.scheduler is not None
        if not self._meta_llm_available:
            return
        slots = self.portfolio.slots
        if len(slots) < self.num_strategies:
            # Filling comes first, and no strategy is replaced meanwhile: replacements put
            # strategies in warm-up, and in the S7 run with Flint they kept one in warm-up at
            # every pass, so the last slot was never filled
            if solution_iter >= self.next_fill and not self.scheduler.any_in_warm_up(slots):
                await self._fill_slot(solution_iter)
            return
        for slot in list(slots):
            if self.judges[slot.strategy_id].stagnated():
                await self._replace(slot.strategy_id, solution_iter)
                return

    async def _fill_slot(self, solution_iter: int) -> None:
        """Write a strategy for an empty slot and deploy it at the end of the slots."""
        await self._archive_initial_strategy()
        written = await self._write_strategy(solution_iter, self._search_initial_code)
        if written is None or not self._deploy(written, solution_iter, position=None):
            self._log("write_failed", solution_iter, purpose="fill")
            self._leave_empty(solution_iter, "a strategy for it could not be written")
            return
        self._log(
            "deployed",
            solution_iter,
            strategy_id=written.strategy_id,
            strategy=str(written.number),
            slot=len(self.portfolio.slots),
        )
        logger.info(
            "%s Strategy %d deployed in slot %d of %d (iteration %d)",
            LOG_PREFIX,
            written.number,
            len(self.portfolio.slots),
            self.num_strategies,
            solution_iter,
        )

    def _leave_empty(self, solution_iter: int, why: str) -> None:
        """Leave a slot empty for W iterations (P9)."""
        assert self._switch_interval is not None
        self.next_fill = solution_iter + self._switch_interval
        self._log("left_empty", solution_iter, until=self.next_fill, why=why)
        logger.info("%s A slot stays empty until iteration %d: %s", LOG_PREFIX, self.next_fill, why)

    async def _replace(self, strategy_id: str, solution_iter: int) -> None:
        """Replace a stagnated strategy in its slot. Its archive entry gets its score first, as
        EvoX scores a strategy before writing its replacement; if no replacement can be written,
        it keeps its slot for W more passes, as in EvoX."""
        judge = self.judges[strategy_id]
        old = self.portfolio.slot(strategy_id)
        logger.info(
            "%s Strategy %s stagnated (J = %.6f, %d records in %d passes)",
            LOG_PREFIX,
            self._name(strategy_id),
            judge.score(),
            judge.records,
            judge.passes,
        )
        self._log("stagnated", solution_iter, strategy_id=strategy_id, **judge.summary())
        await self._archive_initial_strategy()  # the archive's first entry, if not yet made
        await self._archive_strategy(strategy_id)
        written = await self._write_strategy(solution_iter, old.code, replacing=strategy_id)
        if written is None:
            self._log("write_failed", solution_iter, purpose="replace", strategy_id=strategy_id)
            judge.new_trial()
            return
        position, _ = self.portfolio.remove_slot(strategy_id)
        if not self._deploy(written, solution_iter, position):
            self._log("write_failed", solution_iter, purpose="replace", strategy_id=strategy_id)
            self.portfolio.add_slot(strategy_id, old.database, old.code, False, position)
            judge.new_trial()
            return
        self._log(
            "replaced",
            solution_iter,
            strategy_id=written.strategy_id,
            strategy=str(written.number),
            slot=position + 1,
            replaced_id=strategy_id,
        )
        self.previous[written.strategy_id] = Previous(strategy_id, old.database, old.code)
        self._forget(strategy_id)
        logger.info(
            "%s Strategy %d replaced strategy %s in slot %d (iteration %d)",
            LOG_PREFIX,
            written.number,
            self._name(strategy_id),
            position + 1,
            solution_iter,
        )

    def _deploy(self, written: Written, solution_iter: int, position: Optional[int]) -> bool:
        """Put a written strategy in a slot, after it has received every program of the pool
        (EvoX's migration); False if that fails, the strategy then not deployed."""
        try:
            self.portfolio.add_slot(
                written.strategy_id, written.database, written.code, True, position
            )
            written.database.get_best_program()  # sets its best_program_id, as EvoX does
        except Exception as e:
            logger.warning("%s The new strategy failed while taking the pool: %s", LOG_PREFIX, e)
            self._meta_evolution_failures += 1
            return False
        self.judges[written.strategy_id] = self._new_judge(solution_iter)
        self.pending[written.strategy_id] = written.result
        self.numbers[written.strategy_id] = written.number
        return True

    def _restore_slot(self, strategy_id: str, solution_iter: int, reason: str) -> None:
        """A deployed strategy failed (P9): the strategy it replaced comes back in its slot, with
        the programs stored meanwhile and W more passes; a strategy that replaced none leaves its
        slot empty. Its pending result is dropped, as EvoX drops it."""
        position, _ = self.portfolio.remove_slot(strategy_id)
        self._meta_evolution_failures += 1
        previous = self.previous.pop(strategy_id, None)
        self._forget(strategy_id)
        logger.warning("%s Strategy %s removed: %s", LOG_PREFIX, self._name(strategy_id), reason)
        self._log("removed", solution_iter, strategy_id=strategy_id, slot=position + 1, why=reason)
        if previous is None:
            self._leave_empty(solution_iter, "its strategy failed and replaced none")
            return
        for program in sorted(self.portfolio.programs.values(), key=lambda p: p.iteration_found):
            if program.id not in previous.database.programs:
                try:
                    previous.database.add(
                        copy_for(previous.database, program), iteration=program.iteration_found
                    )
                except Exception:
                    logger.debug("Could not give program %s back", program.id, exc_info=True)
        self.portfolio.add_slot(
            previous.strategy_id, previous.database, previous.code, False, position
        )
        self.judges[previous.strategy_id] = self._new_judge(solution_iter)
        self.pending[previous.strategy_id] = None  # already archived when it was replaced
        assert self.scheduler is not None
        self.scheduler.counts[previous.strategy_id] = self._switch_interval or 0  # no warm-up
        self._log("restored", solution_iter, strategy_id=previous.strategy_id, slot=position + 1)
        logger.warning(
            "%s Strategy %s is back in slot %d",
            LOG_PREFIX,
            self._name(previous.strategy_id),
            position + 1,
        )

    def _forget(self, strategy_id: str) -> None:
        """Drop a strategy that left its slot; its number stays, for the logs."""
        self.judges.pop(strategy_id, None)
        self.pending.pop(strategy_id, None)

    def _name(self, strategy_id: str) -> str:
        if strategy_id == self.initial_id:
            return "initial"
        number = self.numbers.get(strategy_id)
        return str(number) if number is not None else strategy_id[:8]

    # ------------------------------------------------------------------
    # portfolio.jsonl (P12)
    # ------------------------------------------------------------------

    def _log(self, event: str, iteration: int, **fields: Any) -> None:
        """Append one strategy event to portfolio.jsonl."""
        self._write_log({"type": "event", "event": event, "iteration": iteration, **fields})

    def _log_pass(
        self,
        iteration: int,
        attempts: int,
        sampler: Optional[str],
        result: SerializableResult,
        best_before: float,
        record: bool,
    ) -> None:
        """Append one pass to portfolio.jsonl: who sampled it, its child, the best score."""
        child = None if result.error else (result.child_program_dict or {})
        stored = self.portfolio.programs.get((child or {}).get("id") or "")
        slots = [slot.strategy_id for slot in self.portfolio.slots]
        self._write_log(
            {
                "type": "pass",
                "iteration": iteration,
                "attempts": attempts,
                "strategy_id": sampler,
                "strategy": self._name(sampler) if sampler else None,
                "slot": slots.index(sampler) + 1 if sampler in slots else None,
                "child_id": child.get("id") if child else None,
                "parent_id": child.get("parent_id") if child else None,
                "parent_strategy_id": (
                    stored.metadata.get(PARENT_STRATEGY_ID) if stored is not None else None
                ),
                "child_score": self._score_of(result) if child else None,
                "best_before": best_before,
                "best_after": self._get_best_score(),
                "record": record,
                "error": result.error,
            }
        )

    def _log_summaries(self) -> List[Dict[str, Any]]:
        """The active strategies for the log: as active_summaries, without their code."""
        return [
            {key: value for key, value in summary.items() if key != "code"}
            for summary in self.active_summaries()
        ]

    def _write_log(self, record: Dict[str, Any]) -> None:
        try:
            with open(self.log_path, "a") as f:
                f.write(json.dumps(make_json_serializable(record)) + "\n")
        except OSError as e:
            logger.warning("%s Could not write %s: %s", LOG_PREFIX, self.log_path, e)

    # ------------------------------------------------------------------
    # Writing a strategy (EvoX's machinery)
    # ------------------------------------------------------------------

    async def _write_strategy(
        self, solution_iter: int, active_code: str, replacing: Optional[str] = None
    ) -> Optional[Written]:
        """Write and load one strategy with EvoX's strategy writer; None if it fails. Its prompt
        also shows the other active strategies (P8), the one being replaced left out."""
        number = self._num_search_evolutions
        self._num_search_evolutions += 1
        search_stats = self._build_search_stats(solution_iter)
        self.search_controller._prompt_context = {
            "search_stats": search_stats["search_algorithm_stats"],
            "db_stats": search_stats["db_stats"],
            "active_strategies": {
                "num_strategies": self.num_strategies,
                "threshold": self.DEFAULT_IMPROVEMENT_THRESHOLD,
                "strategies": [
                    summary
                    for summary in self.active_summaries()
                    if summary["strategy_id"] != replacing
                ],
            },
        }
        outcome = await self.search_controller.run_discovery(
            start_iteration=number, max_iterations=1, post_process_result=False
        )
        result = outcome if isinstance(outcome, SerializableResult) else None
        if result is None or result.error:
            await handle_generation_failure(
                self.search_outputs_dir, active_code, number, result, solution_iter
            )
            self._meta_evolution_failures += 1
            return None

        child = result.child_program_dict or {}
        child.setdefault("metadata", {})["start_db_stats"] = make_json_serializable(
            search_stats["db_stats"]
        )
        await log_search_algorithm_generated(
            self.search_outputs_dir,
            result,
            number,
            diverge_label=self._diverge_label,
            refine_label=self._refine_label,
        )
        code = child.get("solution") or ""
        try:
            database = self._load_strategy(code)
        except Exception as e:
            logger.error(f"Failed to load search algorithm {child.get('id')}: {e}")
            await handle_generation_failure(
                self.search_outputs_dir, active_code, number, result, solution_iter, "validation"
            )
            self._meta_evolution_failures += 1
            return None
        return Written(child.get("id") or str(uuid.uuid4()), database, code, result, number)

    def _load_strategy(self, code: str) -> ProgramDatabase:
        """Build a strategy's database from its code, as EvoX's switch does, without taking
        the pool yet (that is the portfolio's migration)."""
        if not code:
            raise ValueError("No solution in search result")
        fd, file_path = tempfile.mkstemp(suffix=".py", prefix="evox_search_")
        try:
            with os.fdopen(fd, "w") as f:
                f.write(code)
            db_class, program_class = load_database_from_file(file_path)
        finally:
            if os.path.exists(file_path):
                os.unlink(file_path)
        for label in ("DIVERGE_LABEL", "REFINE_LABEL"):
            if not hasattr(db_class, label):
                setattr(db_class, label, "")
        database = db_class(self.config.search.type, self.config.search.database)
        setattr(database, "_program_class", program_class)
        self._assign_labels_to_db(database)
        self._wrap_add_method(database)
        return database

    # ------------------------------------------------------------------
    # The archive (P7)
    # ------------------------------------------------------------------

    async def _archive_initial_strategy(self) -> None:
        """Before the first strategy is written, put the initial strategy in the archive with
        its score so far, as EvoX does at its first switch."""
        if self.initial_archived:
            return
        judge = self.judges.get(self.initial_id)
        metrics = judge.metrics() if judge else {"combined_score": 0.0}
        program = get_program(
            self.search_controller.config,
            self._search_initial_code,
            self.initial_id,
            metrics,
            self._num_search_evolutions,
        )
        program.metadata = program.metadata or {}
        program.metadata["start_db_stats"] = make_json_serializable(self.start_db_stats)
        program.metadata["end_db_stats"] = make_json_serializable(
            self.database.get_statistics(improvement_threshold=self.DEFAULT_IMPROVEMENT_THRESHOLD)
        )
        result = SerializableResult(
            child_program_dict=program.to_dict(), iteration=self._num_search_evolutions
        )
        self._best_search_score = float(metrics.get("combined_score", 0.0) or 0.0)
        await self.search_controller.postprocess_result(
            result, self._num_search_evolutions, verbose=False
        )
        self.search_controller.database.initial_program_id = program.id
        self.search_controller.database.initial_program_score = self._best_search_score
        self._num_search_evolutions += 1
        self.initial_archived = True

    async def _archive_strategy(self, strategy_id: str) -> None:
        """Give a strategy's archive entry its score: a written strategy enters the archive now,
        as EvoX archives one when it is replaced; the initial strategy's entry is updated."""
        judge = self.judges.get(strategy_id)
        if judge is None:
            return
        metrics = judge.metrics()
        score = float(metrics.get("combined_score", 0.0) or 0.0)
        is_new_best = self._best_search_score is not None and score > self._best_search_score
        if is_new_best or self._best_search_score is None:
            self._best_search_score = score

        if strategy_id == self.initial_id:
            entry = self.search_controller.database.programs.get(strategy_id)
            if entry is not None:
                entry.metrics.update(metrics)
                self.search_controller.database._update_best_program(entry)
            return

        result = self.pending.get(strategy_id)
        if result is None:
            return
        child = result.child_program_dict or {}
        child.setdefault("metrics", {}).update(metrics)
        child.setdefault("metadata", {})["end_db_stats"] = make_json_serializable(
            self.database.get_statistics(improvement_threshold=self.DEFAULT_IMPROVEMENT_THRESHOLD)
        )
        result.child_program_dict = child
        number = self.numbers.get(strategy_id, self._num_search_evolutions)
        await update_saved_search_algorithm_score(
            self.search_outputs_dir,
            number,
            result,
            is_new_best=is_new_best,
            db_stats=self.database.get_statistics(),
        )
        await self.search_controller.postprocess_result(result, number, verbose=False)
        self.pending[strategy_id] = None

    async def _archive_active_strategies(self) -> None:
        """At the end of the run, score the strategies still active, as EvoX scores its last."""
        for slot in list(self.portfolio.slots):
            if slot.strategy_id != self.initial_id or self.initial_archived:
                await self._archive_strategy(slot.strategy_id)

    def active_summaries(self) -> List[Dict[str, Any]]:
        """Each active strategy, in slot order, as its judge sees it (for logs and S5)."""
        summaries = []
        for position, slot in enumerate(self.portfolio.slots):
            judge = self.judges.get(slot.strategy_id)
            summary = judge.summary() if judge else {}
            summary.update(
                slot=position + 1,
                strategy=self._name(slot.strategy_id),
                strategy_id=slot.strategy_id,
                code=slot.code,
            )
            summaries.append(summary)
        return summaries
