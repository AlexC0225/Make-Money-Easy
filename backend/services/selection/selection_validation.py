"""Point-in-time event study of the same ranked lists used by the daily screen.

Each signal receives its own fixed budget. Signal windows may overlap, so their
returns are never compounded or treated as a portfolio equity curve.
"""
from dataclasses import dataclass, field
from statistics import fmean, median

from backend.config import get_settings
from backend.core.execution_policy import execution_cost_policy
from backend.services.trading.position_sizing_service import (
    POSITION_SIZING_CASH_PERCENT, PositionSizingServiceError, resolve_buy_quantity,
)
from backend.services.selection.selection_rules import ROUTES, screen
from backend.utils.fees import calculate_buy_cost, calculate_fee, calculate_tax


HORIZONS = (5, 20)
MIN_COUNT = 30
MIN_DAYS = 10
MIN_COVERAGE = 0.90


def _return(entry, exit_bar, costs):
    # SelectionMarket only exposes complete, confirmed tradable bars. Never
    # substitute a later open or an earlier close for a missing endpoint.
    if entry is None or exit_bar is None:
        return None
    slip = costs['slippage_bps'] / 10_000
    price = entry.open_price * (1 + slip)
    try:
        shares = resolve_buy_quantity(
            available_cash=costs['capital'], fill_price=price, lot_size=1,
            fee_rate=costs['fee_rate'], position_sizing_mode=POSITION_SIZING_CASH_PERCENT,
            buy_quantity=0, cash_allocation_pct=100,
        )
    except PositionSizingServiceError:
        return None
    paid = calculate_buy_cost(price, shares, costs['fee_rate'])
    gross = exit_bar.close_price * (1 - slip) * shares
    proceeds = gross - calculate_fee(gross, costs['fee_rate']) - calculate_tax(gross, costs['tax_rate'])
    return (proceeds - paid) / costs['capital']


@dataclass
class _Sample:
    returns: list[float] = field(default_factory=list)
    benchmarks: list[float] = field(default_factory=list)
    evaluated_days: int = 0
    days: int = 0
    missing: int = 0
    pending: int = 0
    pool_total: int = 0
    pool_complete: int = 0
    non_overlapping_windows: int = 0
    last_exit: int = -1

    def record(self, index, horizon, rows, outcomes, benchmark, pool_count):
        self.pool_total += pool_count
        self.pool_complete += len(outcomes)
        completed = [outcomes[row['code']] for row in rows if row['code'] in outcomes]
        self.missing += len(rows) - len(completed)
        if not completed:
            return
        self.days += 1
        if index >= self.last_exit:
            # A signal at the previous exit close enters on the next open.
            self.non_overlapping_windows += 1
            self.last_exit = index + horizon
        self.returns.extend(completed)
        self.benchmarks.extend([benchmark] * len(completed))

    def summary(self):
        count = len(self.returns)
        mature = count + self.missing
        coverage = count / mature if mature else None
        pool_coverage = self.pool_complete / self.pool_total if self.pool_total else None
        mean = fmean(self.returns) if count else None
        benchmark = fmean(self.benchmarks) if count else None
        return dict(
            count=count, days=self.days, evaluated_days=self.evaluated_days,
            non_overlapping_windows=self.non_overlapping_windows,
            missing=self.missing, pending=self.pending,
            coverage=coverage, benchmark_coverage=pool_coverage,
            mean=mean, median=median(self.returns) if count else None,
            worst=min(self.returns) if count else None,
            win_rate=sum(r > 0 for r in self.returns) / count if count else None,
            benchmark=benchmark, excess=mean - benchmark if count else None,
            sufficient=(count >= MIN_COUNT and self.days >= MIN_DAYS
                        and coverage >= MIN_COVERAGE and pool_coverage >= MIN_COVERAGE),
        )


def _stage(market, dates, costs):
    samples = {route: {h: _Sample() for h in HORIZONS} for route in ROUTES}
    for index, day in enumerate(dates):
        stocks = market.eligible(day)
        if not stocks:
            continue
        results = screen(stocks, market.reports(day), day)
        for h in HORIZONS:
            # Both endpoints must lie in this segment. A cross-boundary trade
            # contributes to neither the training nor the holdout statistics.
            if index + h >= len(dates):
                for route, result in results.items():
                    samples[route][h].pending += len(result['rows'])
                continue
            for route, result in results.items():
                if result['evaluated']:
                    samples[route][h].evaluated_days += 1
            if not any(result['rows'] for result in results.values()):
                continue
            opens = market.bars[dates[index + 1]]
            closes = market.bars[dates[index + h]]
            # Same universe, costs and trading dates for every route. Keep
            # membership fixed at the signal close even if liquidity later fades.
            outcomes = {}
            for code in stocks:
                value = _return(opens.get(code), closes.get(code), costs)
                if value is not None:
                    outcomes[code] = value
            benchmark = fmean(outcomes.values()) if outcomes else None
            for route, result in results.items():
                if result['rows']:
                    samples[route][h].record(index, h, result['rows'], outcomes, benchmark, len(stocks))

    return dict(
        start=dates[0].isoformat() if dates else None,
        end=dates[-1].isoformat() if dates else None,
        sessions=len(dates),
        routes={route: {str(h): sample.summary() for h, sample in by_horizon.items()}
                for route, by_horizon in samples.items()},
    )


def replay(market) -> dict:
    """Split trading dates before screening, without choosing rules from outcomes."""
    dates = market.dates
    split = len(dates) * 2 // 3
    costs = dict(execution_cost_policy(get_settings()), capital=100_000, slippage_bps=10)
    return dict(
        costs=costs,
        minimums=dict(count=MIN_COUNT, days=MIN_DAYS, coverage=MIN_COVERAGE),
        in_sample=_stage(market, dates[:split], costs),
        out_of_sample=_stage(market, dates[split:], costs),
    )
