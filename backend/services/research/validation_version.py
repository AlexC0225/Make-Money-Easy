"""Version the shared assumptions of a daily selection study separately from its strategy."""
from functools import cache
from importlib import import_module
import inspect

from backend.config import Settings
from backend.core.execution_policy import execution_cost_policy
from backend.services.backtests.backtest_experiment import content_version, engine_manifest


@cache
def _implementation_version() -> str:
    # The backtest engine covers fills, sizing, costs and performance. Selection
    # additionally depends on the market calendar, data gates and entry ranking.
    modules = (
        'backend.services.market.daily_data_readiness',
        'backend.services.market.trading_calendar_service',
        'backend.services.research.validation_market',
        'backend.services.research.validation_universe',
        'backend.services.research.research_qualification',
        'backend.services.research.candidate_ranking',
        'backend.services.research.strategy_validation',
    )
    sources = {name: inspect.getsource(import_module(name)) for name in modules}
    return content_version({'engine': engine_manifest(), 'selection': sources})


def validation_version(settings: Settings) -> str:
    # Slippage is a per-study input captured in the request and execution policy.
    costs = execution_cost_policy(settings)
    costs.pop('slippage_bps')
    return 'selection-v1-' + content_version({
        'implementation': _implementation_version(),
        'costs': costs,
        'lot_size': settings.default_lot_size,
    })
