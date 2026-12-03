"""
The strategy judge (parallel_evox addition, plan P6 and P7): how one active strategy is doing,
from its own iterations only.

With K strategies sharing one pool, the run's best score cannot say which strategy stalled, so
each strategy is judged on its own passes (one ``sample()`` of it: one pass of EvoX's loop,
whatever retries it takes). For the child of each pass:

    gain g = the child's score - the run's best score just before the child was stored

and the pass sets a **record** when g > threshold. A pass without a child (every attempt
failed) sets none.

- **Stagnation (P6):** ``window`` of the strategy's passes in a row without a record. Its trial
  starts when it is deployed, so it is never judged before ``window`` passes of its own.
  With EvoX's threshold (0.01) and window (``switch_interval``), a strategy alone is judged as
  EvoX judges it: EvoX counts the passes in which the run's best score rose by 0.01 or less, and
  that rise is the gain of the pass's child. (One difference: the very first pass of an EvoX run
  is never counted, as EvoX has no earlier best score to compare with.)
- **Score (P7):** EvoX's J, from EvoX's own ``LogWindowScorer``, with the strategy's credited
  improvement (the sum of its children's positive gains) in place of the run's improvement during
  its window. With one strategy the two are equal: the run's best score only rises, by the
  positive gains of the children, one after another.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from skydiscover.optimize.search.evox.utils.search_scorer import LogWindowScorer


class StrategyJudge:
    """Judges one active strategy from the children of its own passes."""

    def __init__(
        self,
        window: int,
        threshold: float,
        best_start: float,
        start_iteration: Optional[int] = None,
    ):
        # W: the passes without a record that make the strategy stagnate
        self.window: int = window
        # The smallest gain that is a record (EvoX: 0.01)
        self.threshold: float = threshold
        # The run's best score, and its iteration, when the strategy was deployed
        self.best_start: float = best_start
        self.start_iteration: Optional[int] = start_iteration
        # Each pass's gain, None for a pass without a child, and whether it set a record
        self.gains: List[Optional[float]] = []
        self.set_records: List[bool] = []
        # The passes since the last record, or since the trial began if later
        self.passes_without_record: int = 0

    # ------------------------------------------------------------------
    # Recording
    # ------------------------------------------------------------------

    def record_pass(self, child_score: Optional[float], best_before: float) -> bool:
        """Note one pass of the strategy; return True if its child set a record.

        child_score is None when the pass gave no child; best_before is the run's best score
        just before the child was stored.
        """
        gain = None if child_score is None else child_score - best_before
        record = gain is not None and gain > self.threshold
        self.gains.append(gain)
        self.set_records.append(record)
        self.passes_without_record = 0 if record else self.passes_without_record + 1
        return record

    def new_trial(self) -> None:
        """Give the strategy window more passes before it is judged again (plan P9: its
        replacement could not be written)."""
        self.passes_without_record = 0

    # ------------------------------------------------------------------
    # Judging
    # ------------------------------------------------------------------

    @property
    def passes(self) -> int:
        """The strategy's passes so far."""
        return len(self.gains)

    @property
    def records(self) -> int:
        """How many of its passes set a record."""
        return sum(self.set_records)

    def passes_until_stagnation(self) -> int:
        """How many more passes without a record make the strategy stagnate; 0 once it has."""
        return max(self.window - self.passes_without_record, 0)

    def stagnated(self) -> bool:
        """True once window passes in a row set no record."""
        return self.passes_without_record >= self.window

    def credited_gain(self) -> float:
        """How much the strategy's children raised the run's best score: the sum of their
        positive gains."""
        return sum(gain for gain in self.gains if gain is not None and gain > 0)

    def metrics(self) -> Dict[str, Any]:
        """The strategy's score as EvoX records it in a strategy's archive entry, from EvoX's
        own scorer: ``combined_score`` (J), the window's start, end and horizon."""
        return LogWindowScorer().compute_metrics(
            start_score=self.best_start,
            best_scores=[self.best_start + self.credited_gain()],
            horizon=self.window,
            start_iteration=self.start_iteration,
        )

    def score(self) -> float:
        """The strategy's J."""
        return float(self.metrics()["combined_score"])

    def summary(self) -> Dict[str, Any]:
        """What other parts show of the strategy (logs, the strategy prompt): its passes, its
        records, its credited gain and its score."""
        return {
            "passes": self.passes,
            "records": self.records,
            "credited_gain": self.credited_gain(),
            "score": self.score(),
            "passes_until_stagnation": self.passes_until_stagnation(),
        }
