"""Declared research capabilities; quote observation does not imply minute history."""

INTRADAY_UNAVAILABLE_REASON = '尚未建立可驗證的歷史分鐘資料與盤中策略；盤中回測不可用，不會改用日線。'


def research_capabilities() -> dict:
    return {
        'after_close': {'label': '收盤分析', 'data_granularity': '1d',
                        'candidate_available': True, 'backtest_available': True,
                        'quote_observation_available': False, 'reason_code': None,
                        'reason': '使用已完成交易日的日線；收盤訊號供後續交易決策。'},
        'intraday': {'label': '盤中觀察', 'data_granularity': 'quote_snapshot',
                     'candidate_available': False, 'backtest_available': False,
                     'quote_observation_available': True, 'reason_code': 'minute_history_unavailable',
                     'reason': INTRADAY_UNAVAILABLE_REASON},
    }
