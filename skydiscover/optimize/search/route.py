"""
Routing for search algorithms.

Maps the ``--search`` flag to the right database, controller, and program class
at runtime.  The registries and factory functions live in ``registry.py``;
this module wires up implementations and provides ``get_discovery_controller``.
"""

import logging

from skydiscover.optimize.search.adaevolve.controller import AdaEvolveController
from skydiscover.optimize.search.adaevolve.database import AdaEvolveDatabase
from skydiscover.optimize.search.beam_search.database import BeamSearchDatabase

# Algorithm implementations
from skydiscover.optimize.search.best_of_n.database import BestOfNDatabase
from skydiscover.optimize.search.claude_code.controller import ClaudeCodeController
from skydiscover.optimize.search.claude_code.database import ClaudeCodeDatabase
from skydiscover.optimize.search.default_discovery_controller import (
    DiscoveryController,
    DiscoveryControllerInput,
)
from skydiscover.optimize.search.evox.controller import CoEvolutionController
from skydiscover.optimize.search.evox.database.search_strategy_db import SearchStrategyDatabase
from skydiscover.optimize.search.evox.parallel_controller import ParallelCoEvolutionController
from skydiscover.optimize.search.gepa_native.controller import GEPANativeController
from skydiscover.optimize.search.gepa_native.database import GEPANativeDatabase
from skydiscover.optimize.search.openevolve_native.database import OpenEvolveNativeDatabase
from skydiscover.optimize.search.registry import (
    _CONTROLLER_REGISTRY,
    register_controller,
    register_database,
)
from skydiscover.optimize.search.topk.database import TopKDatabase

logger = logging.getLogger(__name__)


######################### ROUTING #########################


def get_discovery_controller(controller_input: DiscoveryControllerInput) -> DiscoveryController:
    """
    Get the discovery controller for a given search type.

    Returns the registered controller class, or the default DiscoveryController
    if none is registered.
    """
    search_type = controller_input.config.search.type
    controller_class = _CONTROLLER_REGISTRY.get(search_type, DiscoveryController)
    controller_class = _parallel_evox_class(controller_input, controller_class)
    logger.debug(f"Using controller {controller_class.__name__} for search type '{search_type}'")
    return controller_class(controller_input)


def _parallel_evox_class(controller_input: DiscoveryControllerInput, controller_class):
    """Parallel EvoX (parallel_evox addition): with search.num_strategies > 1, EvoX's controller
    is ParallelCoEvolutionController; with 1, the class looked up is returned unchanged."""
    search = controller_input.config.search
    num_strategies = getattr(search, "num_strategies", 1)
    if num_strategies == 1:
        return controller_class
    if search.type != "evox":
        raise ValueError(
            f"search.num_strategies = {num_strategies} needs search type 'evox', got {search.type!r}"
        )
    return ParallelCoEvolutionController


######################### AUTO-REGISTRATION #########################

register_database("best_of_n", BestOfNDatabase)
register_database("beam_search", BeamSearchDatabase)
register_database("topk", TopKDatabase)

# AdaEvolve
register_database("adaevolve", AdaEvolveDatabase)
register_controller("adaevolve", AdaEvolveController)

# OpenEvolve Native
register_database("openevolve_native", OpenEvolveNativeDatabase)

# EvoX
register_controller("evox", CoEvolutionController)
register_database("evox_meta", SearchStrategyDatabase)

# GEPA Native: guided evolution with acceptance gating and merge
register_database("gepa_native", GEPANativeDatabase)
register_controller("gepa_native", GEPANativeController)

# Claude Code: single-agent baseline running Claude CLI in a container
register_database("claude_code", ClaudeCodeDatabase)
register_controller("claude_code", ClaudeCodeController)
