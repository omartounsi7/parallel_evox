"""Tests for Parallel EvoX (parallel_evox addition), step S0: config fields and routing."""

from types import SimpleNamespace

import pytest

from skydiscover.optimize.config import Config, SearchConfig
from skydiscover.optimize.search.default_discovery_controller import DiscoveryController
from skydiscover.optimize.search.evox.controller import CoEvolutionController
from skydiscover.optimize.search.evox.parallel_controller import ParallelCoEvolutionController
from skydiscover.optimize.search.registry import _CONTROLLER_REGISTRY
from skydiscover.optimize.search.route import _parallel_evox_class


def controller_input(search_type: str, num_strategies: int) -> SimpleNamespace:
    """The part of a DiscoveryControllerInput that routing reads."""
    search = SimpleNamespace(type=search_type, num_strategies=num_strategies)
    return SimpleNamespace(config=SimpleNamespace(search=search))


def routed(search_type: str, num_strategies: int) -> type:
    """The controller class route.py would build, without building it."""
    registered = _CONTROLLER_REGISTRY.get(search_type, DiscoveryController)
    return _parallel_evox_class(controller_input(search_type, num_strategies), registered)


class TestConfig:
    def test_defaults(self):
        search = SearchConfig()
        assert search.num_strategies == 1
        assert search.scheduler == "round_robin"

    def test_from_yaml_dict(self):
        config = Config.from_dict(
            {"search": {"type": "evox", "num_strategies": 3, "scheduler": "round_robin"}}
        )
        assert config.search.num_strategies == 3
        assert config.search.scheduler == "round_robin"

    def test_omitted_stays_one(self):
        config = Config.from_dict({"search": {"type": "evox"}})
        assert config.search.num_strategies == 1

    @pytest.mark.parametrize("bad", [0, -2, "3", 2.5])
    def test_rejects_bad_num_strategies(self, bad):
        with pytest.raises(ValueError, match="num_strategies"):
            Config.from_dict({"search": {"type": "evox", "num_strategies": bad}})

    def test_rejects_unknown_scheduler(self):
        with pytest.raises(ValueError, match="scheduler"):
            Config.from_dict({"search": {"type": "evox", "scheduler": "bandit"}})


class TestRouting:
    def test_one_strategy_is_skydiscovers_evox(self):
        # k = 1 must be skydiscover's controller itself, not the subclass (plan P1)
        assert routed("evox", 1) is CoEvolutionController

    def test_several_strategies_use_the_parallel_controller(self):
        assert routed("evox", 3) is ParallelCoEvolutionController
        assert issubclass(ParallelCoEvolutionController, CoEvolutionController)

    @pytest.mark.parametrize("search_type", ["topk", "best_of_n", "adaevolve"])
    def test_other_searches_unchanged(self, search_type):
        registered = _CONTROLLER_REGISTRY.get(search_type, DiscoveryController)
        assert routed(search_type, 1) is registered

    def test_several_strategies_need_evox(self):
        with pytest.raises(ValueError, match="needs search type 'evox'"):
            routed("topk", 2)
