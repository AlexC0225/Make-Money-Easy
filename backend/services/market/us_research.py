"""Stateless USD studies. Only the price/volume rule is shared with other markets."""
from dataclasses import asdict
from datetime import date, datetime
from decimal import Decimal
from statistics import fmean
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from backend.services.market.us_daily import NY, daily_bars, normalize_symbol
from backend.strategies.structure_strategy import StructureStrategy

STRATEGIES = {
    'trend': 'tw_trend_strength_long',
    'breakout': 'tw_base_breakout_long',
    'pullback': 'tw_trend_pullback_long',
}


class Study(BaseModel):
    model_config = ConfigDict(extra='forbid', allow_inf_nan=False)
    symbol: str = Field(max_length=16)
    strategy: Literal['trend', 'breakout', 'pullback'] = 'trend'
    source: Literal['csv', 'yahoo']
    csv_text: str = Field(default='', max_length=1_000_000)
    start_date: date | None = None
    end_date: date | None = None
    capital: float = Field(default=10000, ge=1, le=1e9)
    fee_bps: float = Field(default=0, ge=0, le=1000)
    slippage_bps: float = Field(default=5, ge=0, le=1000)


def _bars_with_averages(bars):
    closes, volumes = [], []
    for bar in bars:
        closes.append(bar.close_price)
        volumes.append(bar.volume)
        yield {
            **asdict(bar),
            'volume_ma20': fmean(volumes[-20:]) if len(volumes) >= 20 else None,
            **{f'ma{n}': fmean(closes[-n:]) if len(closes) >= n else None for n in (5, 10, 20, 60, 120, 200)},
        }


def _assessment(signal):
    s = signal.snapshot
    return {
        'signal': signal.signal, 'reason': signal.reason,
        'conditions': [{**item, 'unit': 'USD' if item['unit'] == '元' else item['unit']}
                       for item in s['research_evidence']['conditions']],
        **{key: s[key] for key in ('trigger', 'trigger_label', 'structure_level', 'structure_label',
                                    'protective_stop', 'atr14', 'protection_atr', 'hold_reason', 'exit_rule')},
        'rsi2': None, 'rsi14': None, 'holding_days': None, 'max_holding_days': None,
    }


def _simulate(spec, strategy, bars, first):
    # Avoid dropping a share when cash exactly covers the order (e.g. 16,408 / 164.08).
    fee = Decimal(str(spec.fee_bps)) / 10000
    slip = Decimal(str(spec.slippage_bps)) / 10000
    peak = cash = equity = capital = Decimal(str(spec.capital))
    fees = drawdown = Decimal(0)
    unfilled = 0
    trades = []
    position = None
    signal = None
    for i in range(first - 1, len(bars)):
        bar = bars[i]
        # Only the previous close's decision is known at this open.
        if signal and signal.signal in ('BUY', 'SELL'):
            buy = signal.signal == 'BUY'
            price = Decimal(str(bar.open_price)) * (1 + slip if buy else 1 - slip)
            quantity = int(cash // (price * (1 + fee))) if buy else position['quantity']
            if quantity:
                charge = price * quantity * fee
                fees += charge
                cash += (-quantity if buy else quantity) * price - charge
                trades.append({'side': signal.signal, 'date': bar.trade_date, 'signal_date': signal.trade_date,
                               'price': float(price), 'quantity': quantity, 'fee': float(charge), 'reason': signal.reason})
                position = {'entry_price': float(price), 'entry_date': bar.trade_date, 'quantity': quantity} if buy else None
            else:
                unfilled += 1
        equity = cash + (position['quantity'] * Decimal(str(bar.close_price)) if position else 0)
        peak = max(peak, equity)
        drawdown = max(drawdown, 1 - equity / peak)
        signal = strategy.evaluate(bars[:i+1], position)
    # Same first available open, share granularity, costs and end-of-study mark.
    basis = Decimal(str(bars[first].open_price)) * (1 + slip) * (1 + fee)
    benchmark = (capital // basis) * (Decimal(str(bars[-1].close_price)) - basis)
    return {
        'start_date': bars[first].trade_date, 'equity': float(equity), 'fees': float(fees), 'unfilled': unfilled,
        'total_return': float((equity - capital) / capital), 'max_drawdown': float(drawdown),
        'benchmark_return': float(benchmark / capital), 'trades': trades,
        'pending': signal.signal if signal.signal != 'HOLD' else None,
    }, {**_assessment(signal), **position} if position else None


def analyze(spec: Study):
    symbol = normalize_symbol(spec.symbol)
    if spec.source == 'yahoo' and spec.csv_text:
        raise ValueError('請只選擇一種日線來源。')
    if spec.start_date and spec.end_date and spec.start_date > spec.end_date:
        raise ValueError('回測起始日不能晚於截止日。')
    now = datetime.now(NY)
    bars = daily_bars(spec.source, symbol, spec.csv_text, now.date())
    if spec.end_date:
        bars = [bar for bar in bars if bar.trade_date <= spec.end_date]
    strategy = StructureStrategy(STRATEGIES[spec.strategy])
    warmup = strategy.minimum_required_history
    if len(bars) <= warmup:
        raise ValueError(f'截止前共 {len(bars)} 筆，至少需 {warmup + 1} 筆完整日線，含 {warmup} 筆暖身及次一開盤。')
    first = warmup
    if spec.start_date:
        first = next((i for i, bar in enumerate(bars) if bar.trade_date >= spec.start_date), None)
        if first is None:
            raise ValueError('選定區間內沒有日線，請核對回測日期。')
        if first < warmup:
            raise ValueError(f'起始日前需有 {warmup} 筆暖身日線，此來源最早可從 {bars[warmup].trade_date} 回測。')
    performance, holding = _simulate(spec, strategy, bars, first)
    # The chart contract distinguishes historical availability from execution eligibility.
    return {
        'code': symbol, 'name': symbol, 'source': spec.source, 'currency': 'USD',
        'strategy': spec.strategy, 'title': strategy.title, 'version': strategy.version,
        'bars': list(_bars_with_averages(bars)), 'entry': _assessment(strategy.evaluate(bars)),
        'holding': holding, 'holding_strategy': None, 'historical': True, 'analysis_error': None,
        'qualification': {'eligible': False, 'reason': '僅供歷史研究，未開放交易。'},
        'readiness': {'status': 'ready', 'ready': True, 'latest_data_date': bars[-1].trade_date,
                      'expected_data_date': None, 'checked_at': now, 'retryable': False,
                      'reason': '僅核對提供的日線，未核對交易日曆。', 'missing_dates': [],
                      'policy_version': 'us-history-1'},
        'costs': {'fee_rate': spec.fee_bps / 10000, 'tax_rate': 0, 'minimum_fee': 0},
        'capital': spec.capital, 'fee_bps': spec.fee_bps, 'slippage_bps': spec.slippage_bps,
        'performance': performance,
    }
