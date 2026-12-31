"""Stateless USD studies. Only the price/volume rule is shared with other markets."""
from dataclasses import asdict
from datetime import date, datetime, timedelta
from decimal import Decimal
from statistics import fmean
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from backend.services.market.us_daily import NY, daily_bars, normalize_symbol
from backend.services.market.us_sessions import session_close, supports_year
from backend.services.portfolio.simulation_cash import CashScope
from backend.strategies.classic import STRATEGIES, assessment


class QuoteRequest(BaseModel):
    model_config = ConfigDict(extra='forbid', allow_inf_nan=False)
    symbol: str = Field(max_length=16)
    strategy: Literal['sma200_trend', 'donchian_20_10', 'momentum_12_1'] = 'sma200_trend'
    source: Literal['csv', 'yahoo']
    csv_text: str = Field(default='', max_length=1_000_000)
    end_date: date | None = None


class Study(QuoteRequest):
    start_date: date | None = None
    capital: float = Field(default=10000, ge=0.01, le=1e9)
    cash_scope: CashScope | None = None
    expected_cash: float | None = Field(default=None, gt=0, allow_inf_nan=False)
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


def _study_calendar(bars, end_date):
    """Check only the bars needed to evaluate this study, including the initial decision."""
    partial = False
    observed = {bar.trade_date for bar in bars}
    day = bars[0].trade_date
    through = bars[-1].trade_date
    if end_date:
        through = min(end_date, datetime.now(NY).date() - timedelta(days=1))
    while day <= through:
        if supports_year(day.year):
            if session_close(day):
                if day not in observed:
                    raise ValueError(f'缺少 {day} 美股日線，請補齊資料後再驗證。原訊號不延後成交。')
            elif day in observed:
                raise ValueError(f'{day} 美股休市，請核對日線日期後再驗證。')
        elif day.weekday() < 5:
            # Outside published calendars, an absent weekday cannot be assumed closed.
            partial = True
            if day not in observed:
                raise ValueError(f'無法確認 {day} 美股是否休市，請縮短回測期間，避免將訊號延後成交。')
        day += timedelta(days=1)
    return 'weekday_fallback' if partial else 'NYSE'


def _simulate(spec, strategy, bars, first):
    # Avoid dropping a share when cash exactly covers the order (e.g. 16,408 / 164.08).
    fee = Decimal(str(spec.fee_bps)) / 10000
    slip = Decimal(str(spec.slippage_bps)) / 10000
    peak = cash = equity = capital = Decimal(str(spec.capital))
    fees = drawdown = Decimal(0)
    unfilled = 0
    trades = []
    curve = []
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
        if i >= first:
            curve.append({'date': bar.trade_date, 'equity': float(equity)})
        peak = max(peak, equity)
        drawdown = max(drawdown, 1 - equity / peak)
        signal = strategy.evaluate(bars[:i+1], position)
    # Same first available open, share granularity, costs and end-of-study mark.
    basis = Decimal(str(bars[first].open_price)) * (1 + slip) * (1 + fee)
    benchmark = (capital // basis) * (Decimal(str(bars[-1].close_price)) - basis)
    return {
        'start_date': bars[first].trade_date, 'equity': float(equity), 'fees': float(fees), 'unfilled': unfilled,
        'total_return': float((equity - capital) / capital), 'max_drawdown': float(drawdown),
        'benchmark_return': float(benchmark / capital), 'trades': trades, 'curve': curve,
        'pending': signal.signal if signal.signal != 'HOLD' else None,
    }, {**assessment(signal, currency='USD'), **position} if position else None


def _chart(spec: QuoteRequest):
    symbol = normalize_symbol(spec.symbol)
    if spec.source == 'yahoo' and spec.csv_text:
        raise ValueError('請只選擇一種日線來源。')
    now = datetime.now(NY)
    bars = daily_bars(spec.source, symbol, spec.csv_text, now.date())
    if spec.end_date:
        bars = [bar for bar in bars if bar.trade_date <= spec.end_date]
    strategy = STRATEGIES[spec.strategy]
    warmup = strategy.minimum_required_history
    if len(bars) < warmup:
        raise ValueError(f'截至指定日期共 {len(bars)} 筆日線，{strategy.title}至少需要 {warmup} 筆完整日線。')
    # The chart contract distinguishes historical availability from execution eligibility.
    return {
        'code': symbol, 'name': symbol, 'source': spec.source, 'currency': 'USD',
        'strategy': spec.strategy, 'title': strategy.title, 'version': strategy.version,
        'minimum_history': warmup, 'bars': list(_bars_with_averages(bars)),
        'entry': assessment(strategy.evaluate(bars), currency='USD'),
        'historical': True, 'analysis_error': None,
        'qualification': {'eligible': False, 'reason': '僅供歷史研究，未開放交易。'},
        'readiness': {'status': 'ready', 'ready': True, 'latest_data_date': bars[-1].trade_date,
                      'expected_data_date': None, 'checked_at': now, 'retryable': False,
                      'reason': '僅核對提供的日線，未核對交易日曆。', 'missing_dates': [],
                      'policy_version': 'us-history-1'},
    }, bars


def quote(spec: QuoteRequest):
    chart, _ = _chart(spec)
    return {'symbol': chart['code'], **chart}


def reference(symbol: Literal['SPY', 'QQQ']):
    """Retrieve public ETF prices separately so a quote outage cannot block a simulation."""
    bars = daily_bars('yahoo', symbol, '', datetime.now(NY).date())
    return {
        'symbol': symbol, 'source': 'yahoo',
        'bars': [{'trade_date': bar.trade_date, 'open_price': bar.open_price,
                  'close_price': bar.close_price} for bar in bars],
    }


def analyze(spec: Study):
    if spec.start_date and spec.end_date and spec.start_date > spec.end_date:
        raise ValueError('回測起始日不能晚於截止日。')
    chart, bars = _chart(spec)
    warmup = chart['minimum_history']
    if len(bars) <= warmup:
        raise ValueError(f'截止前共 {len(bars)} 筆，至少需 {warmup + 1} 筆完整日線，含 {warmup} 筆暖身及次一開盤。')
    first = warmup
    if spec.start_date:
        first = next((i for i, bar in enumerate(bars) if bar.trade_date >= spec.start_date), None)
        if first is None:
            raise ValueError('選定區間內沒有日線，請核對回測日期。')
        if first < warmup:
            raise ValueError(f'起始日前需有 {warmup} 筆暖身日線，此來源最早可從 {bars[warmup].trade_date} 回測。')
    calendar = _study_calendar(bars[first - warmup:], spec.end_date)
    chart['readiness'].update(
        policy_version='us-study-2',
        reason=('已核對回測和暖身期間的美股交易日。' if calendar == 'NYSE' else
                '部分年份缺少美股日曆，該段僅確認平日連續，無法核對休市日。'),
    )
    performance, holding = _simulate(spec, STRATEGIES[spec.strategy], bars, first)
    costs = {'fee_rate': spec.fee_bps / 10000, 'tax_rate': 0, 'minimum_fee': 0}
    return {
        **chart, 'holding': holding, 'holding_strategy': None,
        'costs': costs,
        'execution_policy': {
            'id': 'us_next_open_v2', 'version': 2, 'currency': 'USD',
            'signal_cutoff': 'daily_close', 'execution_timing': 'next_market_open',
            'calendar': calendar, 'slippage_bps': spec.slippage_bps, **costs,
            'missing_session': 'require_continuous_history',
            'label': '收盤判斷，次一美股交易日開盤模擬成交',
            'comparison_note': '美股回測採美元及獨立費率。日線缺日或無法判定休市時，中止本次驗證。',
        },
        'capital': spec.capital, 'fee_bps': spec.fee_bps, 'slippage_bps': spec.slippage_bps,
        'performance': performance,
    }
