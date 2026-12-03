"""Tests for the "Other Active Search Algorithms" part of the strategy prompt (parallel_evox
addition), step S5."""

from pathlib import Path
from typing import List
from unittest.mock import patch

import pytest

from skydiscover.optimize.config import load_config
from skydiscover.optimize.context_builder.evox import formatters as fmt
from skydiscover.optimize.context_builder.evox.builder import EvoxContextBuilder
from skydiscover.optimize.search.base_database import Program

EVOX_DIR = Path(__file__).resolve().parents[2] / "skydiscover/optimize/search/evox"
INITIAL_STRATEGY = (EVOX_DIR / "database/initial_search_strategy.py").read_text()

GREEDY = '''# EVOLVE-BLOCK-START
class EvolvedProgramDatabase:
    """Greedy: always the best program as parent, refined."""
# EVOLVE-BLOCK-END
'''


def active(others: List[dict], count: int = 3) -> dict:
    return {"num_strategies": count, "threshold": 0.01, "strategies": others}


class TestDescribeStrategy:
    def test_the_class_docstring(self):
        assert fmt.describe_strategy(GREEDY) == (
            "Greedy: always the best program as parent, refined."
        )
        assert fmt.describe_strategy(INITIAL_STRATEGY).startswith(
            "Initial search strategy database."
        )

    def test_the_module_docstring_then_a_comment(self):
        assert fmt.describe_strategy('"""Tiers by score."""\nx = 1\n') == "Tiers by score."
        code = "# EVOLVE-BLOCK-START\n# UCB over parents\nx = (\n"  # not valid Python
        assert fmt.describe_strategy(code) == "UCB over parents"

    def test_long_descriptions_are_cut(self):
        text = fmt.describe_strategy('"""' + "word " * 200 + '"""')
        assert len(text) <= fmt.DESCRIPTION_LIMIT and text.endswith("...")

    def test_nothing_to_describe(self):
        assert fmt.describe_strategy("x = 1\n") == "(no description in its code)"


class TestFormat:
    def test_absent_for_evox(self):
        assert fmt.format_active_strategies(None) == ""
        assert fmt.format_active_strategies({}) == ""

    def test_the_other_active_strategies(self):
        text = fmt.format_active_strategies(
            active(
                [
                    {
                        "slot": 1,
                        "code": INITIAL_STRATEGY,
                        "passes": 12,
                        "records": 1,
                        "score": 0.0123,
                    },
                    {"slot": 3, "code": GREEDY, "passes": 4, "records": 0, "score": 0.0},
                ]
            )
        )
        assert text.startswith("## Other Active Search Algorithms")
        assert "3 search algorithms are active at once" in text
        assert "about 1 in 3 of the run's iterations" in text
        assert "### Active algorithm in slot 1" in text
        assert "### Active algorithm in slot 3" in text
        assert "- Approach: Greedy: always the best program as parent, refined." in text
        assert "Iterations chosen so far: 12; records set: 1" in text
        assert "more than 0.0100" in text and "score so far: 0.0123" in text
        assert "complements these" in text

    def test_no_other_strategy_yet(self):
        text = fmt.format_active_strategies(active([], count=2))
        assert "2 search algorithms are active at once" in text
        assert "No other algorithm is active right now" in text
        assert "### Active algorithm" not in text


class FakePool:
    def __init__(self, models_cfg):
        self.models_cfg = models_cfg


@pytest.fixture
def builder():
    config = load_config(str(EVOX_DIR / "config/search.yaml"))
    with patch("skydiscover.optimize.context_builder.evox.builder.LLMPool", FakePool):
        return EvoxContextBuilder(config, use_llm_stats_insight=False)


def user_message(builder, **extra) -> str:
    context = {
        "search_stats": {
            "window_start_iteration": 20,
            "total_iterations": 100,
            "search_window_horizon": 10,
            "improvement_threshold": 0.01,
        },
        **extra,
    }
    current = Program(id="s", solution=INITIAL_STRATEGY, metrics={"combined_score": 0.0})
    return builder.build_prompt(current_program={"": current}, context=context)["user"]


class TestStrategyPrompt:
    def test_evox_prompt_unchanged(self, builder):
        # Without the controller's key, nothing is added after EvoX's window text
        message = user_message(builder)
        window = fmt.format_search_window_context(
            {
                "search_stats": {
                    "window_start_iteration": 20,
                    "total_iterations": 100,
                    "search_window_horizon": 10,
                    "improvement_threshold": 0.01,
                }
            }
        )
        assert window + "\n\n## Solution Population Statistics" in message
        assert "Other Active Search Algorithms" not in message

    def test_parallel_prompt_shows_the_others(self, builder):
        others = active([{"slot": 2, "code": GREEDY, "passes": 5, "records": 0, "score": 0.0}])
        message = user_message(builder, active_strategies=others)
        part = fmt.format_active_strategies(others)
        assert "\n\n" + part + "\n\n## Solution Population Statistics" in message
