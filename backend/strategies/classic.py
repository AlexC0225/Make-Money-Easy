"""Long-only daily rules. All time offsets count completed trading sessions."""
from dataclasses import dataclass
from math import isfinite
from statistics import fmean

from backend.strategies.base import StrategySignal
from backend.strategies.research_evidence import condition, research_evidence


@dataclass(frozen=True)
class ClassicStrategy:
    name: str
    title: str
    description: str
    minimum_required_history: int
    hold_reason: str
    exit_rule: str
    risk: str
    version = '1'
    analysis_context = 'after_close'
    execution_timing = 'next_market_open'
    trade_frequency = 'daily_open_once'
    is_long_only = True

    @staticmethod
    def _price(value):
        if value is None or not isfinite(value) or value <= 0:
            raise ValueError('缺少有效的日線價格，請補齊行情。')
        return value

    @staticmethod
    def valid_channel(bar):
        return (all(value is not None and isfinite(value) and value > 0
                    for value in (bar.low_price, bar.high_price, bar.close_price))
                and bar.low_price <= bar.close_price <= bar.high_price)

    def evaluate(self, prices, position_context=None) -> StrategySignal:
        minimum = self.minimum_required_history
        if len(prices) < minimum:
            raise ValueError(f'{self.title}至少需要 {minimum} 筆日線，含訊號日。')
        latest = prices[-1]
        value = close = self._price(latest.close_price)
        metric = '收盤價'
        if self.name == 'sma200_trend':
            trigger = level = fmean(self._price(bar.close_price) for bar in prices[-200:])
            trigger_label = level_label = '200 日簡單移動平均線'
            exit_operator = '<='
        elif self.name == 'donchian_20_10':
            # The signal bar must not move its own breakout or exit threshold.
            previous = prices[-21:-1]
            if not all(self.valid_channel(bar) for bar in previous):
                raise ValueError('唐奇安通道需要前 20 日完整且合理的最高、最低與收盤價。')
            trigger = max(bar.high_price for bar in previous)
            level = min(bar.low_price for bar in previous[-10:])
            trigger_label, level_label = '前 20 日最高價', '前 10 日最低價'
            exit_operator = '<'
        elif self.name == 'momentum_12_1':
            # t−21 and t−252 are 22 and 253 bars from the end, including t.
            value = self._price(prices[-22].close_price)
            trigger = level = self._price(prices[-253].close_price)
            metric, trigger_label = '21 個交易日前收盤價', '252 個交易日前收盤價'
            level_label = trigger_label
            exit_operator = '<='
        else:
            raise ValueError('無此策略。')

        entry = condition(self.name, f'{metric}高於{trigger_label}', value, '>', trigger, '元')
        exit_check = condition('exit', self.exit_rule, value, exit_operator, level, '元')
        exit_now = exit_check['passed']
        holding = (position_context or {}).get('quantity', 0) > 0
        if holding:
            action, reason = ('SELL', self.exit_rule) if exit_now else ('HOLD', self.hold_reason)
        else:
            action = 'BUY' if entry['passed'] else 'HOLD'
            comparison = '高於' if entry['passed'] else '未高於'
            reason = f'{metric} {value:g} {comparison}{trigger_label} {trigger:g}。'
        evidence = research_evidence([entry], [self.exit_rule, self.risk])
        evidence['invalidation'] = '以每日收盤資料重新判斷。持有後，' + self.exit_rule
        snapshot = {
            'research_evidence': evidence, 'close': close, 'metric_label': metric,
            'exit_condition': exit_check,
            'trigger': trigger, 'trigger_label': trigger_label,
            'structure_level': level, 'structure_label': level_label,
            'hold_reason': self.hold_reason, 'exit_rule': self.exit_rule,
            'thesis_intact': not exit_now if holding else None,
        }
        return StrategySignal(self.name, action, reason, latest.trade_date, snapshot)


STRATEGIES = {strategy.name: strategy for strategy in (
    ClassicStrategy(
        'sma200_trend', '200 日均線趨勢',
        '收盤價高於含當日在內的 200 日簡單移動平均線時進場，回到均線或以下時退出。',
        200, '收盤價仍高於 200 日均線。', '收盤價低於或等於 200 日均線時退出。',
        '長期均線反應較慢，橫盤時可能反覆進出。'),
    ClassicStrategy(
        'donchian_20_10', '唐奇安通道突破（20／10 日）',
        '收盤價突破前 20 日最高價時進場，跌破前 10 日最低價時退出。兩個區間都不含當日。',
        21, '收盤價未跌破前 10 日最低價。', '收盤價跌破前 10 日最低價時退出。',
        '短暫突破後可能迅速回落，跳空也可能使成交價偏離通道。'),
    ClassicStrategy(
        'momentum_12_1', '12−1 個月動能',
        '以 252 與 21 個交易日前的收盤價計算報酬，略過最近一個月。報酬為正時進場，回到零或以下時退出。',
        253, '略過最近 21 個交易日的動能仍為正。', '21 個交易日前收盤價低於或等於 252 個交易日前收盤價時退出。',
        '近期漲跌未納入計算，急跌或趨勢反轉時可能延遲退出。'),
)}


def assessment(signal: StrategySignal, *, currency='元') -> dict:
    """One presentation of the exact inputs used for screening and charting."""
    s = signal.snapshot
    return {
        'signal': signal.signal, 'reason': signal.reason,
        'conditions': [dict(item, unit=currency) for item in s['research_evidence']['conditions']],
        'exit_condition': dict(s['exit_condition'], unit=currency),
        'holding_signal': 'SELL' if s['exit_condition']['passed'] else 'HOLD',
        **{key: s[key] for key in ('metric_label', 'trigger', 'trigger_label', 'structure_level',
                                    'structure_label', 'hold_reason', 'exit_rule')},
    }
