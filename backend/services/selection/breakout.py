"""Pure, single-symbol replay of the price and volume scenario shown on Today's Ideas.

The caller supplies an ordered market calendar and one confirmed bar or None for
each session. The first 20 sessions only warm up the rule. No orders are placed.
"""
from datetime import date
from math import floor, isfinite

from backend.services.market.twse_splits import unverified_split_reason
from backend.services.research.research_qualification import price_bar_issue, valid_turnover
from backend.services.research.validation_market import ValidationBar
from backend.services.selection.opportunity_signals import EXIT_LOOKBACK, LOOKBACK, breakout_terms, price_facts
from backend.services.trading.position_sizing_service import PositionSizingServiceError, resolve_buy_quantity
from backend.utils.fees import calculate_fee, calculate_tax

# Forward records preserve this version and the actual fee rates at capture.
VERSION = 'tw-volume-breakout-v1'


def _screen(bars):
    # Keep the same TW input gate as Today's Ideas. US quote bars lack turnover.
    window = bars[-(LOOKBACK + 1):]
    if any(isinstance(bar, ValidationBar) and (not valid_turnover(bar) or price_bar_issue(bar)) for bar in window):
        return False, None
    facts = price_facts(window)
    terms = breakout_terms(facts)
    return facts is not None, {**facts, **terms} if terms else None


def signal(bars):
    return _screen(bars)[1]


def _tradable_open(bar):
    # A missing high/low/close discovered later must not cancel the opening trade.
    return (bar is not None and bar.trading_status in (None, 'tradable')
            and bar.open_price is not None and isfinite(bar.open_price) and bar.open_price > 0
            and bar.volume is not None and isfinite(bar.volume) and bar.volume > 0)


def _pending(trigger):
    return dict(signal_date=trigger['day'], signal_close=trigger['price'], ratio=trigger['ratio'],
                floor=trigger['floor'], ceiling=trigger['ceiling'], exit_reference=trigger['exit_reference'],
                status='pending', reason='等待下一交易日開盤。', reason_code='pending',
                entry_check_date=None, opening=None, buy_date=None, buy_price=None, quantity=0,
                sell_date=None, sell_price=None, exit_signal_date=None, exit_misses=[],
                pnl=None, return_rate=None, buy_fee=0, sell_fee=0, tax=0, slippage=0,
                volume_conflicts=0, unchecked_days=0)


def _buy(trade, day, bar, cash, fee_rate, slippage):
    """Gate on the unmodified opening quote, then size using the simulated fill."""
    trade.update(entry_check_date=day, opening=bar.open_price if bar else None)
    if not bar:
        trade.update(status='skipped', reason_code='missing_open', reason='次日缺少可靠行情，放棄買入。')
        return
    if bar.open_price <= trade['floor']:
        trade.update(status='skipped', reason_code='below_breakout', reason='開盤未高於突破價，放棄買入。')
        return
    if bar.open_price > trade['ceiling']:
        trade.update(status='skipped', reason_code='above_ceiling', reason='開盤高於訊號收盤的 101%，放棄買入。')
        return

    price = round(bar.open_price * (1 + slippage), 6)
    # The default research estimate floors 10% of cash to two decimal places.
    budget = floor(cash * 10) / 100
    try:
        quantity = resolve_buy_quantity(available_cash=budget, fill_price=price, fee_rate=fee_rate, lot_size=1,
                                        position_sizing_mode='cash_percent', buy_quantity=0, cash_allocation_pct=100)
    except PositionSizingServiceError as exc:
        if exc.reason_code != 'insufficient_cash':
            raise
        trade.update(status='skipped', reason_code='budget', reason='預算不足以支付一股及買入手續費。')
        return

    fee = calculate_fee(price * quantity, fee_rate)
    trade.update(status='open', reason_code='open', reason='開盤符合條件，仍持有。', buy_date=day, buy_price=price,
                 buy_fee=fee, quantity=quantity, slippage=(price - bar.open_price) * quantity,
                 volume_conflicts=int(quantity > bar.volume))


def _sell(trade, day, bar, settings, slippage, late):
    if late or not bar:
        reason = '確認退出條件時已過開盤，不回填賣出。' if late else '退出日缺少可靠行情，未賣出。'
        trade['exit_misses'].append(dict(signal_date=trade['exit_signal_date'], date=day, reason=reason))
        trade.update(status='open', exit_signal_date=None, reason_code='missed_exit', reason=reason)
        return
    price = round(bar.open_price * (1 - slippage), 6)
    amount = price * trade['quantity']
    fee = calculate_fee(amount, settings.default_fee_rate)
    tax = calculate_tax(amount, settings.default_tax_rate)
    trade.update(status='closed', reason_code='closed', reason='收盤跌破前 10 日低點，次日開盤賣出。',
                 sell_date=day, sell_price=price, sell_fee=fee, tax=tax)
    trade['slippage'] += (bar.open_price - price) * trade['quantity']
    trade['volume_conflicts'] += int(trade['quantity'] > bar.volume)


def _check_exit(trade, day, bar, prior):
    if not bar or not all(prior):
        trade.update(reason_code='missing_exit_data', reason='缺少連續日線，無法檢查退出條件。')
        return False
    level = min(row.low_price for row in prior)
    trade['exit_reference'] = level
    if bar.close_price < level:
        trade.update(status='exit_pending', exit_signal_date=day, reason_code='exit_pending',
                     reason='收盤跌破前 10 日低點，等待下一交易日開盤賣出。')
    elif trade['reason_code'] != 'missed_exit':
        trade.update(reason_code='open', reason='尚未跌破前 10 日低點，仍持有。')
    return True


def simulate(code: str, days: list[date], bars: list[ValidationBar | None], capital: float, settings,
             *, slippage_bps=0, first_only=False, late_exits: set[date] | None = None):
    """Each order is good for one opening. An exit always needs its own close signal.

    first_only evaluates a single forward observation without re-entering on later
    signals. Full-session volume is an ex-post warning, never a position size.
    """
    if len(days) <= LOOKBACK or len(days) != len(bars):
        raise ValueError('需要 20 個暖機交易日、至少一個判斷日，並保留缺漏日的位置。')
    if any(a >= b for a, b in zip(days, days[1:])) or any(
            bar is not None and bar.trade_date != day for day, bar in zip(days, bars)):
        raise ValueError('交易日與日線未依日期配對。')
    if not isfinite(capital) or capital <= 0 or not 0 <= slippage_bps < 10_000:
        raise ValueError('請確認模擬本金及滑價。')
    if issue := unverified_split_reason(code, days[0], days[-1]):
        raise ValueError(issue)
    prices = [bar if bar and not price_bar_issue(bar) else None for bar in bars]
    slippage = slippage_bps / 10_000
    cash = peak = capital
    drawdown = 0
    checked = unchecked = 0
    active = None
    trades, curve = [], []
    for i in range(LOOKBACK, len(days)):
        day = days[i].isoformat()
        opening = bars[i] if _tradable_open(bars[i]) else None
        # Open comes first. Today's close cannot change an opening instruction.
        if active and active['status'] == 'pending':
            _buy(active, day, opening, cash, settings.default_fee_rate, slippage)
            if active['status'] == 'skipped':
                active = None
            else:
                mark = active['buy_price']
                cost = active['buy_price'] * active['quantity'] + active['buy_fee']
                cash -= cost
        elif active and active['status'] == 'exit_pending':
            _sell(active, day, opening, settings, slippage, late_exits and days[i] in late_exits)
            if active['status'] == 'closed':
                proceeds = active['sell_price'] * active['quantity'] - active['sell_fee'] - active['tax']
                cash += proceeds
                active.update(pnl=round(proceeds - cost, 2), return_rate=(proceeds - cost) / cost)
                active = None

        equity = cash
        bar = prices[i]
        if active:
            if bar:
                mark = bar.close_price
            market_value = active['quantity'] * mark
            equity += market_value
            active.update(pnl=round(market_value - cost, 2), return_rate=(market_value - cost) / cost)
            if not _check_exit(active, day, bar, prices[i - EXIT_LOOKBACK:i]):
                unchecked += 1
                active['unchecked_days'] += 1
        elif not first_only or i == LOOKBACK:
            ready, trigger = _screen(prices[i - LOOKBACK:i + 1])
            checked += int(ready)
            if trigger:
                active = _pending(trigger)
                trades.append(active)

        peak = max(peak, equity)
        drawdown = max(drawdown, 1 - equity / peak)
        curve.append(dict(date=day, equity=round(equity, 2)))

    for trade in trades:
        trade['slippage'] = round(trade['slippage'], 2)
    closed = [t for t in trades if t['status'] == 'closed']
    equity = curve[-1]['equity']
    return dict(start=days[LOOKBACK].isoformat(), end=days[-1].isoformat(), capital=capital, equity=equity,
                total_return=equity / capital - 1 if checked else None, max_drawdown=drawdown if checked else None,
                signal_count=len(trades), closed_count=len(closed),
                win_rate=sum(t['pnl'] > 0 for t in closed) / len(closed) if closed else None,
                fees=sum(t['buy_fee'] + t['sell_fee'] for t in trades), taxes=sum(t['tax'] for t in trades),
                slippage=round(sum(t['slippage'] for t in trades), 2),
                missing_days=prices[LOOKBACK:].count(None), warmup_gaps=prices[:LOOKBACK].count(None),
                unchecked_days=unchecked, volume_conflicts=sum(t['volume_conflicts'] for t in trades),
                curve=curve, trades=trades)
