"""Tests for scripts/compare_runs.py and portfolio.jsonl (parallel_evox addition), step S6."""

import importlib.util
import json
import math
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from tests.search.test_parallel_controller import INITIAL_STRATEGY, Script, run

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "compare_runs.py"
spec = importlib.util.spec_from_file_location("compare_runs", SCRIPT)
compare_runs = importlib.util.module_from_spec(spec)
sys.modules["compare_runs"] = compare_runs  # its dataclasses look it up
spec.loader.exec_module(compare_runs)

SCORES = {3: 0.6, 12: 0.7, 20: 0.75, 26: 0.8}


@pytest.fixture(scope="module")
def parallel_run(tmp_path_factory):
    """A fake K = 3 run of 30 iterations; its run folder."""
    tmp = tmp_path_factory.mktemp("k3")
    run(tmp, Script(SCORES, INITIAL_STRATEGY), iterations=30)
    return tmp / "out"


@pytest.fixture(scope="module")
def evox_run(tmp_path_factory):
    """A fake K = 1 run (skydiscover's own EvoX) of 30 iterations; its run folder."""
    tmp = tmp_path_factory.mktemp("k1")
    run(tmp, Script(SCORES, INITIAL_STRATEGY), iterations=30, num_strategies=1)
    return tmp / "out"


class TestPortfolioLog:
    def test_one_line_per_pass_and_the_events(self, parallel_run):
        lines = [json.loads(line) for line in open(parallel_run / "portfolio.jsonl")]
        passes = [line for line in lines if line["type"] == "pass"]
        events = [line["event"] for line in lines if line["type"] == "event"]
        assert len(passes) == 30
        assert events[0] == "start" and events[-1] == "end"
        assert events.count("deployed") == 2  # slots 2 and 3
        assert "stagnated" in events and "replaced" in events
        records = [p for p in passes if p["record"]]
        assert [p["child_score"] for p in records] == [0.6, 0.7, 0.75, 0.8]
        assert all(p["best_after"] >= p["best_before"] for p in passes)


class TestLoadRun:
    def test_the_curve(self, parallel_run):
        loaded = compare_runs.load_run(str(parallel_run))
        curve = loaded.curve()
        assert loaded.iterations == 30 and len(curve) == 31
        assert curve[0] == 0.5 and curve[-1] == 0.8
        assert all(a <= b for a, b in zip(curve, curve[1:]))
        assert curve[2] == 0.5 and curve[3] == 0.6  # the record at the 3rd solution call
        assert loaded.best_iteration == 26

    def test_the_budget(self, parallel_run):
        loaded = compare_runs.load_run(str(parallel_run))
        assert len(loaded.children) == 30
        assert loaded.writes == len(list((parallel_run / "search").glob("iteration_*")))
        assert loaded.failed_writes == 0
        assert loaded.num_strategies == 3 and loaded.threshold == 0.01

    def test_an_evox_run(self, evox_run):
        loaded = compare_runs.load_run(str(evox_run))
        assert loaded.curve()[-1] == 0.8
        assert loaded.passes == [] and loaded.num_strategies == 1
        assert loaded.writes > 0
        assert compare_runs.strategy_credit(loaded) is None  # no strategy tags


class TestCredit:
    def test_the_credits_add_up_to_the_runs_rise(self, parallel_run):
        credit = compare_runs.strategy_credit(compare_runs.load_run(str(parallel_run)))
        total = sum(row["gain"] for row in credit["strategies"])
        assert total == pytest.approx(0.8 - 0.5)
        assert sum(row["records"] for row in credit["strategies"]) == 4
        assert sum(row["children"] for row in credit["strategies"]) == 30
        parents = credit["parents"]
        assert parents["other"] + parents["own"] + parents["seed"] == parents["children"] == 30
        assert {row["strategy"] for row in credit["strategies"]} >= {"initial", "1", "2"}


class TestStatistics:
    def test_mean_and_interval(self):
        mean, half = compare_runs.mean_ci([1.0, 2.0, 3.0])
        assert mean == 2.0
        assert half == pytest.approx(4.303 * 1.0 / math.sqrt(3))
        assert compare_runs.mean_ci([0.5]) == (0.5, None)

    def test_ticks_cover_the_values(self):
        ticks = compare_runs.nice_ticks(0.8814, 0.8837)
        assert ticks[0] <= 0.8814 and ticks[-1] >= 0.8837


class TestReport:
    def test_two_arms(self, parallel_run, evox_run, tmp_path):
        out = tmp_path / "report"
        compare_runs.main(
            [
                "--arm", "EvoX", str(evox_run),
                "--arm", "Parallel EvoX", str(parallel_run),
                "--out", str(out),
            ]
        )  # fmt: skip
        summary = (out / "summary.md").read_text()
        assert "| EvoX | 1 | 0.8000 |" in summary
        assert "| Parallel EvoX | 1 | 0.8000 |" in summary
        assert "### Parallel EvoX: out" in summary and "### EvoX" not in summary
        rows = (out / "per_iteration.csv").read_text().splitlines()
        assert rows[0] == "arm,run,iteration,best_so_far" and len(rows) == 1 + 2 * 31
        svg = ET.parse(out / "best_so_far.svg").getroot()
        assert svg.tag.endswith("svg")
        assert len(svg.findall(".//{http://www.w3.org/2000/svg}polyline")) == 4  # 2 runs, 2 means

    def test_held_out_scores(self, parallel_run, tmp_path):
        evaluator = tmp_path / "heldout.py"
        evaluator.write_text("def evaluate_heldout(path):\n    return {'combined_score': 0.42}\n")
        out = tmp_path / "report"
        compare_runs.main(
            ["--arm", "P", str(parallel_run), "--heldout", str(evaluator), "--out", str(out)]
        )
        assert "| P | 0.4200 | 0.4200 |" in (out / "summary.md").read_text()
