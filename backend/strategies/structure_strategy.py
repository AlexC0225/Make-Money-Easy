"""Three daily research setups. The same rules drive charts, selection and fills."""
from math import isfinite
from statistics import fmean

from backend.db.models.market_data import DailyPrice
from backend.strategies.base import StrategySignal
from backend.strategies.research_evidence import condition, research_evidence


class StructureStrategy:
    version = '1'
    analysis_context = 'after_close'
    minimum_required_history = 65
    signal_history_days = 22
    execution_timing = 'next_market_open'
    trade_frequency = 'daily_open_once'
    is_long_only = True
    trend_return = .05
    max_base_width = .12
    breakout_volume = 1.5
    max_pullback_distance = .02
    max_pullback_volume = .9
    atr_period = 14
    initial_stop_atr_multiple = 2.
    trailing_stop_atr_multiple = 2.5

    _definitions = {
        'tw_trend_strength_long': (
            '趨勢動能', '均線多頭、60 日線走升，20 日報酬超過 5%，成交量不低於前 20 日均量。',
            '收盤守住 20 日線，20 日線仍高於 60 日線。',
            '收盤跌破 20 日線，或 20 日線不再高於 60 日線。'),
        'tw_base_breakout_long': (
            '型態突破', '前 20 日箱體寬度不超過 12%，收盤突破箱頂，量達前 20 日均量的 1.5 倍。',
            '收盤留在原箱頂之上，且守住 20 日線。',
            '收盤跌回原箱頂下方，或跌破 20 日線。'),
        'tw_trend_pullback_long': (
            '趨勢回檔', '多頭趨勢中，昨日量縮回測 20 日線附近，今日收上 20 日線並突破昨高。',
            '收盤守住回測低點，且 20 日線仍高於 60 日線。',
            '收盤跌破回測低點，或 20 日線不再高於 60 日線。'),
    }

    def __init__(self, name: str):
        self.name = name
        title, description, self.hold_reason, self.exit_rule = self._definitions[name]
        self.title = f'{title}（研究中）'
        self.description = f'{description} 持有期間依技術結構與 ATR 保護價退出，不設固定天數。'

    @classmethod
    def catalog(cls):
        return {name: cls(name) for name in cls._definitions}

    def _atr(self, prices):
        window = prices[-(self.atr_period + 1):]
        return fmean(max(bar.high_price, prev.close_price) - min(bar.low_price, prev.close_price)
                     for prev, bar in zip(window, window[1:]))

    def _setup(self, bars, ma20, ma60):
        close, prev = bars[-1].close_price, bars[-2]
        avg_volume = fmean(bar.volume for bar in bars[-21:-1])
        volume_ratio = bars[-1].volume / avg_volume if avg_volume else 0.
        if self.name == 'tw_base_breakout_long':
            top = max(bar.high_price for bar in bars[-21:-1])
            bottom = min(bar.low_price for bar in bars[-21:-1])
            return [
                condition('base_width', '前 20 日箱體寬度', (top - bottom) / bottom, '<=', self.max_base_width, '比例'),
                condition('breakout', '收盤突破箱頂', close, '>', top, '元'),
                condition('relative_volume', '今日量 ÷ 前 20 日均量', volume_ratio, '>=', self.breakout_volume, '倍'),
            ], top, '箱頂'
        trend = [
            condition('ma20_above_ma60', '20 日線高於 60 日線', ma20, '>', ma60, '元'),
            condition('rising_ma60', '60 日線高於 5 日前', ma60, '>', fmean(bar.close_price for bar in bars[-65:-5]), '元'),
            condition('close_above_ma20', '收盤站上 20 日線', close, '>', ma20, '元'),
        ]
        if self.name == 'tw_trend_pullback_long':
            previous_ma = fmean(bar.close_price for bar in bars[-21:-1])
            previous_volume = fmean(bar.volume for bar in bars[-22:-2])
            return [*trend,
                condition('pullback_distance', '昨收與昨日 20 日線距離', abs(prev.close_price - previous_ma) / previous_ma,
                          '<=', self.max_pullback_distance, '比例'),
                condition('pullback_volume', '昨日量 ÷ 此前 20 日均量', prev.volume / previous_volume if previous_volume else 0.,
                          '<=', self.max_pullback_volume, '倍'),
                condition('pullback_traded', '昨日有成交', prev.volume, '>', 0, '股'),
                condition('reclaim', '收盤突破昨高', close, '>', prev.high_price, '元'),
            ], prev.high_price, '昨高'
        anchor = bars[-21].close_price
        return [*trend,
            condition('return20', '20 日報酬', (close - anchor) / anchor, '>', self.trend_return, '比例'),
            condition('relative_volume', '今日量 ÷ 前 20 日均量', volume_ratio, '>=', 1., '倍'),
        ], max(ma20, anchor * (1 + self.trend_return)), '動能門檻'

    def evaluate(self, prices: list[DailyPrice], position_context: dict | None = None) -> StrategySignal:
        bars = prices[-self.minimum_required_history:]
        if len(bars) < self.minimum_required_history:
            raise ValueError('技術結構分析至少需要 65 個交易日。')
        entry = position_context or {}
        holding = entry.get('quantity', 0) > 0
        # Reconstruct the last completed session BEFORE the open fill. Missing
        # entry history must never reset a stop to today's volatility.
        signal_bars, held, required = bars, [], bars
        if holding:
            date = entry.get('entry_date')
            index = next((i for i, bar in enumerate(prices) if bar.trade_date == date), None)
            if index is None or index < self.signal_history_days or not entry.get('entry_price'):
                raise ValueError('缺少進場日期、成本或原始行情，無法還原進場結構，請人工評估。')
            signal_bars = prices[index - self.signal_history_days:index]
            held = prices[index:]
            required = prices[max(0, min(len(prices) - len(bars), index - self.signal_history_days)):]
        if any(bar.volume is None or bar.volume < 0 or
               any(value is None or not isfinite(value) or value <= 0
                   for value in (bar.open_price, bar.low_price, bar.high_price, bar.close_price)) or
               not bar.low_price <= min(bar.open_price, bar.close_price) or
               not bar.high_price >= max(bar.open_price, bar.close_price) for bar in required):
            raise ValueError('日線價格或成交量不完整，無法計算技術結構。')
        close = bars[-1].close_price
        ma20 = fmean(bar.close_price for bar in bars[-20:])
        ma60 = fmean(bar.close_price for bar in bars[-60:])
        conditions, trigger, trigger_label = self._setup(bars, ma20, ma60)
        conditions.append(condition('traded', '今日有成交', bars[-1].volume, '>', 0, '股'))
        atr = self._atr(signal_bars)
        basis = float(entry['entry_price']) if holding else close
        protective = basis - self.initial_stop_atr_multiple * atr
        if held:
            peak = max(bar.close_price for bar in held)
            protective = max(protective, peak - self.trailing_stop_atr_multiple * atr)
        level, label = ma20, '20 日線'
        if self.name == 'tw_base_breakout_long':
            ceiling = max(bar.high_price for bar in signal_bars[-21:-1])
            if ceiling > level:
                level, label = ceiling, '原箱頂' if holding else '箱頂'
        if self.name == 'tw_trend_pullback_long':
            level, label = signal_bars[-2].low_price, '回測低點'
        trend_broken = self.name != 'tw_base_breakout_long' and ma20 <= ma60
        hold_reason = self.hold_reason
        protection_rule = '收盤跌破保護價亦退出。以進場參考價減 2 倍訊號日 ATR(14)，與持有後最高收盤減 2.5 倍同一 ATR 取高者。'
        exit_rule = self.exit_rule + protection_rule
        if close < protective:
            broken = '收盤跌破 ATR 保護價。'
        elif close < level:
            broken = f'收盤跌破{label}，原結構失效。'
        elif trend_broken:
            broken = '20 日線不再高於 60 日線。'
        else:
            broken = None
        evidence = research_evidence(conditions, [
            exit_rule, '保護價以收盤確認，次一可執行時點可能跳空，損失可能超過試算。'])
        evidence['invalidation'] = '未進場時以當日條件重新判斷。持有後，' + exit_rule
        snapshot = {
            'research_evidence': evidence, 'close': close, 'ma20': ma20, 'ma60': ma60,
            'trigger': trigger, 'trigger_label': trigger_label, 'structure_level': level, 'structure_label': label,
            'protective_stop': protective if protective > 0 else None, 'atr14': self._atr(bars),
            'protection_atr': atr, 'hold_reason': hold_reason, 'exit_rule': exit_rule,
            'thesis_intact': broken is None if holding else None,
        }
        if holding:
            action, reason = ('SELL', broken) if broken else ('HOLD', hold_reason)
        else:
            failed = [item['label'] for item in conditions if not item['passed']]
            action = 'HOLD' if failed else 'BUY'
            reason = '尚未符合「' + '、'.join(failed) + '」。' if failed else self._definitions[self.name][1]
        return StrategySignal(self.name, action, reason, bars[-1].trade_date, snapshot)
