"""End-to-end tests of the Parallel EvoX controller (parallel_evox addition), step S4.

Whole runs through skydiscover's ``run_discovery``, with a fake LLM pool: solution requests get
programs whose score follows a script, strategy requests get strategy code, and the guide
model's summaries get plain text. No network, no real model.
"""

import json
import textwrap
from pathlib import Path
from typing import Any, Dict, List
from unittest.mock import patch

import pytest

from skydiscover.optimize.api import run_discovery
from skydiscover.optimize.config import Config, LLMModelConfig
from skydiscover.optimize.llm.base import LLMResponse
from skydiscover.optimize.search.evox.database.portfolio_database import (
    PARENT_STRATEGY_ID,
    STRATEGY_ID,
)
from skydiscover.optimize.search.evox.parallel_controller import ParallelCoEvolutionController

SOLUTION_TASK = "SOLUTION TASK: raise SCORE."

EVALUATOR = textwrap.dedent("""\
    import re

    def evaluate(program_path):
        text = open(program_path).read()
        match = re.search(r"SCORE = ([0-9.]+)", text)
        return {"combined_score": float(match.group(1)) if match else 0.0}
    """)

SEED = "# seed\nSCORE = 0.5\n"

INITIAL_STRATEGY = (
    Path(__file__).resolve().parents[2]
    / "skydiscover/optimize/search/evox/database/initial_search_strategy.py"
).read_text()

# A strategy that passes EvoX's validation (at most about 13 programs), then fails at run time
BREAKS_LATER = INITIAL_STRATEGY.replace(
    "        candidates = list(self.programs.values())\n",
    "        candidates = list(self.programs.values())\n"
    "        if len(candidates) > 15:\n"
    "            raise RuntimeError('broken strategy')\n",
)
assert BREAKS_LATER != INITIAL_STRATEGY


class Script:
    """What the fake models answer: solution scores by call, and strategy code."""

    def __init__(self, scores: Dict[int, float], strategy_code: str):
        self.scores = scores  # the n-th solution call's score; 0.4 otherwise
        self.strategy_code = strategy_code
        self.solution_calls = 0
        self.strategy_calls = 0
        self.strategy_prompts: List[str] = []  # the user message of each strategy request

    def answer(self, system_message: str, messages: List[Dict[str, Any]]) -> str:
        if SOLUTION_TASK in (system_message or ""):
            self.solution_calls += 1
            score = self.scores.get(self.solution_calls, 0.4)
            return f"```python\n# call {self.solution_calls}\nSCORE = {score}\n```"
        if "EvolvedProgramDatabase" in (system_message or ""):
            self.strategy_calls += 1
            self.strategy_prompts.append(messages[-1]["content"])
            code = self.strategy_code.replace(
                "# EVOLVE-BLOCK-START", f"# EVOLVE-BLOCK-START\n# strategy {self.strategy_calls}"
            )
            return f"Here it is.\n```python\n{code}\n```"
        return "A short summary."


def fake_pool_class(script: Script):
    class FakeLLMPool:
        def __init__(self, models_cfg: List[LLMModelConfig]):
            self.models_cfg = models_cfg

        async def check_availability(self, timeout: float = 30.0) -> bool:
            return True

        async def generate(self, system_message, messages, **kwargs) -> LLMResponse:
            return LLMResponse(text=script.answer(system_message, messages))

        async def generate_all(self, system_message, messages, **kwargs):
            return [await self.generate(system_message, messages, **kwargs)]

    return FakeLLMPool


def run(tmp_path, script: Script, iterations: int, num_strategies: int = 3, window: int = 2):
    """Run EvoX with the fake models; return the Parallel EvoX controller after the run, or
    None with num_strategies = 1 (skydiscover's own controller runs then)."""
    evaluator = tmp_path / "evaluator.py"
    evaluator.write_text(EVALUATOR)
    seed = tmp_path / "seed.py"
    seed.write_text(SEED)
    config = Config.from_dict(
        {
            "max_iterations": iterations,
            "diff_based_generation": False,
            "monitor": {"enabled": False},
            "search": {
                "type": "evox",
                "num_strategies": num_strategies,
                "switch_interval": window,
                "share_llm": True,
            },
            "evaluator": {"evaluation_file": str(evaluator), "cascade_evaluation": False},
            "prompt": {"system_message": SOLUTION_TASK},
            "llm": {
                "models": [{"name": "fake-model", "api_key": "fake", "api_base": "http://x:1"}]
            },
        }
    )
    created: List[ParallelCoEvolutionController] = []
    original_init = ParallelCoEvolutionController.__init__

    def recording_init(self, controller_input):
        original_init(self, controller_input)
        created.append(self)

    pool = fake_pool_class(script)
    with (
        patch("skydiscover.optimize.search.default_discovery_controller.LLMPool", pool),
        patch("skydiscover.optimize.context_builder.evox.builder.LLMPool", pool),
        patch.object(ParallelCoEvolutionController, "__init__", recording_init),
    ):
        run_discovery(
            evaluator=str(evaluator),
            initial_program=str(seed),
            config=config,
            output_dir=str(tmp_path / "out"),
            cleanup=False,
        )
    assert len(created) == (1 if num_strategies > 1 else 0)
    return created[0] if created else None


def strategy_ids(controller) -> List[str]:
    return [slot.strategy_id for slot in controller.portfolio.slots]


class TestFullRun:
    @pytest.fixture
    def finished(self, tmp_path):
        # Records at the 3rd and 12th solution calls; everything else is worse than the best
        script = Script({3: 0.6, 12: 0.7}, INITIAL_STRATEGY)
        return run(tmp_path, script, iterations=30), script

    def test_every_slot_is_filled(self, finished):
        controller, _ = finished
        assert len(controller.portfolio.slots) == 3
        assert controller.initial_archived

    def test_every_strategy_holds_every_program(self, finished):
        controller, _ = finished
        pool = set(controller.portfolio.programs)
        assert len(pool) > 20
        for slot in controller.portfolio.slots:
            assert set(slot.database.programs) == pool

    def test_children_are_tagged(self, finished):
        controller, _ = finished
        children = [p for p in controller.portfolio.programs.values() if p.iteration_found > 0]
        assert children and all(STRATEGY_ID in p.metadata for p in children)
        assert all(PARENT_STRATEGY_ID in p.metadata for p in children)
        samplers = {p.metadata[STRATEGY_ID] for p in children}
        assert len(samplers) > 3  # the initial strategy, those filling slots, replacements

    def test_stagnated_strategies_are_replaced_and_archived(self, finished):
        controller, script = finished
        archive = controller.search_controller.database.programs
        # the initial strategy, plus every replaced strategy, each with its score
        assert controller.initial_id in archive
        assert len(archive) >= 2
        assert all("combined_score" in entry.metrics for entry in archive.values())
        # strategies written: 2 to fill the slots, then replacements
        assert script.strategy_calls > 2
        assert controller.initial_id not in strategy_ids(controller)  # it stagnated too

    def test_the_best_program_is_found(self, finished):
        controller, _ = finished
        assert controller.portfolio.get_best_program().metrics["combined_score"] == 0.7

    def test_strategies_take_turns(self, finished):
        # Once two strategies are active, no strategy samples twice in a row, and once all
        # three slots are full, every 3 consecutive passes come from 3 different strategies.
        # (An exclusive warm-up made each new strategy sample alone until it was replaced.)
        controller, _ = finished
        children = sorted(
            (p for p in controller.portfolio.programs.values() if p.iteration_found > 0),
            key=lambda p: p.iteration_found,
        )
        samplers = [p.metadata[STRATEGY_ID] for p in children]
        assert all(a != b for a, b in zip(samplers[2:], samplers[3:]))
        full = samplers[7:]  # the third slot is filled at iteration 6
        assert all(len(set(full[i : i + 3])) == 3 for i in range(len(full) - 2))

    def test_the_initial_strategy_runs_alone_first(self, finished):
        controller, _ = finished
        children = sorted(
            (p for p in controller.portfolio.programs.values() if p.iteration_found > 0),
            key=lambda p: p.iteration_found,
        )
        first_two = [p.metadata[STRATEGY_ID] for p in children[:2]]
        assert first_two == [controller.initial_id] * 2  # its warm-up of W = 2
        assert children[2].metadata[STRATEGY_ID] != controller.initial_id


class TestNoImprovement:
    def test_every_slot_is_filled_even_when_every_strategy_stagnates(self, tmp_path):
        # S7's run with Flint: no child beats the best, every strategy stagnates as soon as it
        # may. Replacing strategies while slots were empty kept one in warm-up at every pass,
        # and the last slot was never filled.
        script = Script({}, INITIAL_STRATEGY)
        controller = run(tmp_path, script, iterations=20)
        assert len(controller.portfolio.slots) == 3
        lines = [json.loads(line) for line in open(tmp_path / "out" / "portfolio.jsonl")]
        events = [line for line in lines if line["type"] == "event"]
        deployed = [e["iteration"] for e in events if e["event"] == "deployed"]
        replaced = [e["iteration"] for e in events if e["event"] == "replaced"]
        assert len(deployed) == 2
        assert replaced and min(replaced) > max(deployed)  # no replacement before the slots fill


class TestFailures:
    def test_a_strategy_that_cannot_be_written_leaves_the_slot_empty(self, tmp_path):
        script = Script({3: 0.6}, "this is not python (")
        controller = run(tmp_path, script, iterations=12)
        assert strategy_ids(controller) == [controller.initial_id]
        assert controller._meta_evolution_failures > 0
        assert len(controller.portfolio.programs) > 10  # the run went on

    def test_a_strategy_that_fails_at_run_time_gives_its_slot_back(self, tmp_path, caplog):
        script = Script({3: 0.6, 12: 0.7}, BREAKS_LATER)
        with caplog.at_level("WARNING"):
            controller = run(tmp_path, script, iterations=30)
        assert "its sample failed" in caplog.text
        # the run finished its iterations, and the pool has every child
        assert controller.portfolio.last_iteration >= 25
        for slot in controller.portfolio.slots:
            assert set(slot.database.programs) == set(controller.portfolio.programs)


class TestStrategyPrompt:
    def test_parallel_prompts_show_the_other_active_strategies(self, tmp_path):
        script = Script({3: 0.6, 12: 0.7}, INITIAL_STRATEGY)
        run(tmp_path, script, iterations=20)
        prompts = script.strategy_prompts
        assert len(prompts) > 2
        assert all("## Other Active Search Algorithms" in p for p in prompts)
        assert all("3 search algorithms are active at once" in p for p in prompts)
        # the first strategy written fills slot 2: the only other is the initial strategy
        assert prompts[0].count("### Active algorithm in slot") == 1
        assert "Approach: Initial search strategy database." in prompts[0]
        # later ones: at most the 2 others, the strategy being replaced left out
        assert all(p.count("### Active algorithm in slot") <= 2 for p in prompts)

    def test_evox_prompts_have_no_such_part(self, tmp_path):
        script = Script({3: 0.6}, INITIAL_STRATEGY)
        assert run(tmp_path, script, iterations=12, num_strategies=1) is None
        assert script.strategy_prompts  # EvoX wrote strategies
        assert not any("Other Active Search Algorithms" in p for p in script.strategy_prompts)
