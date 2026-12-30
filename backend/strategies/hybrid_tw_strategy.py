from statistics import mean

import twstock

from backend.db.models.market_data import DailyPrice
from backend.strategies.base import StrategySignal
from backend.strategies.research_evidence import condition, research_evidence
from backend.strategies.twstock_adapter import TwStockAnalyticsAdapter


class HybridTwStrategy:
    name = "hybrid_tw_strategy"
    version = '1'
    analysis_context = 'after_close'
    title = "台股趨勢與四大買賣點"
    description = "20／60 日均線趨勢搭配成交量與四大買賣點條件。"
    minimum_required_history = 60
    execution_timing = "next_market_open"
    trade_frequency = "signal_based"
    is_long_only = False

    def evaluate(self, prices: list[DailyPrice], position_context: dict | None = None) -> StrategySignal:
        if len(prices) < self.minimum_required_history:
            raise ValueError("Hybrid strategy requires at least 60 trading days of history.")

        latest = prices[-1]
        recent_closes = [item.close_price for item in prices if item.close_price is not None]
        recent_opens = [item.open_price for item in prices if item.open_price is not None]
        recent_highs = [item.high_price for item in prices if item.high_price is not None]
        recent_lows = [item.low_price for item in prices if item.low_price is not None]
        recent_volumes = [item.volume or 0 for item in prices]

        adapter = TwStockAnalyticsAdapter(
            open=[float(value) for value in recent_opens],
            price=[float(value) for value in recent_closes],
            high=[float(value) for value in recent_highs],
            low=[float(value) for value in recent_lows],
            capacity=[int(value) for value in recent_volumes],
        )
        best_four_point = twstock.BestFourPoint(adapter)

        ma20 = adapter.moving_average(adapter.price, 20)[-1]
        ma60 = adapter.moving_average(adapter.price, 60)[-1]
        ma5_series = adapter.moving_average(adapter.price, 5)
        avg_volume20 = round(mean(adapter.capacity[-20:]), 2)
        buy_reason = best_four_point.best_four_point_to_buy()
        sell_reason = best_four_point.best_four_point_to_sell()
        latest_close = float(latest.close_price or 0)
        latest_volume = int(latest.volume or 0)

        snapshot = {
            'research_evidence': research_evidence([
                condition('buy_point', '四大買賣點出現買入條件', bool(buy_reason), '=', True, '條件'),
                condition('ma20_above_ma60', '20 日均線高於 60 日均線', ma20, '>', ma60, '元'),
                condition('close_above_ma20', '收盤價高於 20 日均線', latest_close, '>', ma20, '元'),
                condition('volume', '成交量不低於 20 日平均', latest_volume, '>=', avg_volume20, '股'),
            ], ['出現四大買賣點賣出條件或收盤價跌破 20 日均線會產生賣出判斷。',
                '市場賣出判斷不代表個人已持倉或可放空；模擬交易仍須檢查持股及成交條件。']),
            'best_four_point_buy_reason': buy_reason or None,
            'best_four_point_sell_reason': sell_reason or None,
            "close": latest_close,
            "ma5": ma5_series[-1],
            "ma20": ma20,
            "ma60": ma60,
            "avg_volume20": avg_volume20,
            "latest_volume": latest_volume,
        }

        if buy_reason and ma20 > ma60 and latest_close > ma20 and latest_volume >= avg_volume20:
            return StrategySignal(
                strategy_name=self.name,
                signal="BUY",
                reason=buy_reason,
                trade_date=latest.trade_date,
                snapshot=snapshot,
            )

        if sell_reason or latest_close < ma20:
            return StrategySignal(
                strategy_name=self.name,
                signal="SELL",
                reason=sell_reason or "close_below_ma20",
                trade_date=latest.trade_date,
                snapshot=snapshot,
            )

        return StrategySignal(
            strategy_name=self.name,
            signal="HOLD",
            reason="trend_filter_not_triggered",
            trade_date=latest.trade_date,
            snapshot=snapshot,
        )
