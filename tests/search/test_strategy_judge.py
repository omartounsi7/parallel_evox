"""Tests for the strategy judge (parallel_evox addition), step S3."""

import math
import random
from types import SimpleNamespace

import pytest

from skydiscover.optimize.search.evox.controller import CoEvolutionController
from skydiscover.optimize.search.evox.utils.search_scorer import LogWindowScorer
from skydiscover.optimize.search.evox.utils.strategy_judge import StrategyJudge

THRESHOLD = CoEvolutionController.DEFAULT_IMPROVEMENT_THRESHOLD  # EvoX's 0.01


class TestRecords:
    def test_a_record_is_a_gain_above_the_threshold(self):
        judge = StrategyJudge(window=5, threshold=0.01, best_start=0.5)
        assert judge.record_pass(0.52, best_before=0.5)  # gain 0.02
        assert not judge.record_pass(0.525, best_before=0.52)  # gain 0.005
        assert not judge.record_pass(0.3, best_before=0.525)  # worse
        assert not judge.record_pass(None, best_before=0.525)  # no child
        assert judge.records == 1 and judge.passes == 4

    def test_a_gain_equal_to_the_threshold_is_not_a_record(self):
        judge = StrategyJudge(window=5, threshold=0.25, best_start=0.5)
        assert not judge.record_pass(0.75, best_before=0.5)  # exactly 0.25, as EvoX's '>'


class TestStagnation:
    def test_window_passes_without_a_record(self):
        judge = StrategyJudge(window=3, threshold=0.01, best_start=0.5)
        judge.record_pass(0.4, 0.5)
        judge.record_pass(None, 0.5)
        assert not judge.stagnated() and judge.passes_until_stagnation() == 1
        judge.record_pass(0.505, 0.5)  # a small gain is not a record
        assert judge.stagnated() and judge.passes_until_stagnation() == 0

    def test_a_record_starts_the_count_again(self):
        judge = StrategyJudge(window=2, threshold=0.01, best_start=0.5)
        judge.record_pass(0.4, 0.5)
        judge.record_pass(0.6, 0.5)  # record
        judge.record_pass(0.5, 0.6)
        assert not judge.stagnated()
        judge.record_pass(0.5, 0.6)
        assert judge.stagnated()

    def test_never_judged_before_its_trial(self):
        judge = StrategyJudge(window=4, threshold=0.01, best_start=0.5)
        for _ in range(3):
            judge.record_pass(None, 0.5)
            assert not judge.stagnated()

    def test_a_new_trial(self):
        judge = StrategyJudge(window=2, threshold=0.01, best_start=0.5)
        judge.record_pass(0.4, 0.5)
        judge.record_pass(0.4, 0.5)
        assert judge.stagnated()
        judge.new_trial()  # its replacement could not be written (plan P9)
        assert not judge.stagnated() and judge.passes_until_stagnation() == 2
        judge.record_pass(0.4, 0.5)
        judge.record_pass(0.4, 0.5)
        assert judge.stagnated()


class TestScore:
    def test_evox_formula_on_the_credited_gain(self):
        judge = StrategyJudge(window=10, threshold=0.01, best_start=0.88, start_iteration=7)
        judge.record_pass(0.90, 0.88)  # +0.02
        judge.record_pass(0.80, 0.90)  # worse: not credited
        judge.record_pass(None, 0.90)
        judge.record_pass(0.905, 0.90)  # +0.005: credited, though not a record
        assert judge.credited_gain() == pytest.approx(0.025)
        expected = 0.025 * (1 + math.log(1 + 0.88)) / math.sqrt(10)
        assert judge.score() == pytest.approx(expected)
        metrics = judge.metrics()
        assert metrics["window_start_iteration"] == 7
        assert metrics["search_window_start_score"] == 0.88
        assert metrics["search_window_end_score"] == pytest.approx(0.905)
        assert metrics["search_horizon"] == 10

    def test_same_keys_as_evox_archive_metrics(self):
        judge = StrategyJudge(window=10, threshold=0.01, best_start=0.5)
        evox = LogWindowScorer().compute_metrics(start_score=0.5, best_scores=[0.5], horizon=10)
        assert set(judge.metrics()) == set(evox)

    def test_no_gain_scores_zero(self):
        judge = StrategyJudge(window=10, threshold=0.01, best_start=0.5)
        judge.record_pass(0.2, 0.5)
        assert judge.score() == 0.0

    def test_two_strategies_share_the_runs_gain(self):
        # Interleaved children of two strategies over one pool: each is credited its own
        # children's gains, and the two credits add up to the run's rise.
        a = StrategyJudge(window=10, threshold=0.01, best_start=0.5)
        b = StrategyJudge(window=10, threshold=0.01, best_start=0.5)
        best = 0.5
        for judge, score in [(a, 0.55), (b, 0.52), (b, 0.6), (a, 0.58), (a, 0.62), (b, None)]:
            judge.record_pass(score, best)
            best = max(best, score) if score is not None else best
        assert a.credited_gain() == pytest.approx(0.05 + 0.02)
        assert b.credited_gain() == pytest.approx(0.05)
        assert a.credited_gain() + b.credited_gain() == pytest.approx(best - 0.5)
        assert a.records == 2 and b.records == 1

    def test_summary(self):
        judge = StrategyJudge(window=3, threshold=0.01, best_start=0.5)
        judge.record_pass(0.6, 0.5)
        summary = judge.summary()
        assert summary["passes"] == 1 and summary["records"] == 1
        assert summary["credited_gain"] == pytest.approx(0.1)
        assert summary["passes_until_stagnation"] == 3
        assert summary["score"] == judge.score()


class TestParityWithEvox:
    """A strategy alone is judged as skydiscover's EvoX judges it (plan P6, P7): its
    stagnation test fires on the same pass as EvoX's own, and its J equals EvoX's, run on the
    same passes. EvoX's real method and scorer are used, not copies."""

    @pytest.mark.parametrize("seed", range(300))
    def test_same_stagnation_and_score_as_evox(self, seed):
        rng = random.Random(seed)
        window = rng.randint(1, 6)
        best_start = rng.uniform(0.0, 2.0)
        best = best_start

        # EvoX's state just after it switched to this strategy
        evox = SimpleNamespace(
            _meta_llm_available=True,
            _last_tracked_best_score=best_start,
            _stagnant_count=0,
            _switch_interval=window,
            DEFAULT_IMPROVEMENT_THRESHOLD=THRESHOLD,
            _get_best_score=lambda: best,
        )
        scorer = LogWindowScorer()
        scorer.reset_window(best_start)
        judge = StrategyJudge(window, THRESHOLD, best_start)

        for _ in range(60):
            draw = rng.random()
            if draw < 0.2:
                child = None
            elif draw < 0.55:
                child = best - rng.uniform(0.0, 0.5)
            elif draw < 0.8:
                child = best + rng.uniform(0.0, 0.01)  # a gain too small to be a record
            else:
                child = best + rng.uniform(0.0, 0.08)
            best_before = best
            if child is not None:
                best = max(best, child)

            judge.record_pass(child, best_before)
            scorer.record_step(best)
            evox_fired = CoEvolutionController._should_evolve_search(evox)

            evox_score = scorer.compute_metrics(horizon=window)["combined_score"]
            assert judge.score() == pytest.approx(evox_score, abs=1e-12)
            assert judge.stagnated() == evox_fired
            if evox_fired:
                break
