"""
Parallel EvoX (parallel_evox addition): K search strategies deployed at once.

Used instead of CoEvolutionController when search.num_strategies > 1; with 1, route.py
builds CoEvolutionController itself, so the k = 1 code path is skydiscover's, untouched.
The design is docs/parallel-evox-plan.md (P1 to P12).

Step S0: the class exists and is routed to; it still behaves exactly like its parent.
The portfolio database, the scheduler, the per-strategy judge and the slot logic come in
the following steps.
"""

from skydiscover.optimize.search.default_discovery_controller import DiscoveryControllerInput
from skydiscover.optimize.search.evox.controller import CoEvolutionController


class ParallelCoEvolutionController(CoEvolutionController):
    """Co-evolves solutions with K search strategies active at once over one shared pool."""

    def __init__(self, controller_input: DiscoveryControllerInput):
        super().__init__(controller_input)
        self.num_strategies: int = controller_input.config.search.num_strategies
