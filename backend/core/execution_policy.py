from backend.config import Settings
from backend.core.quote_policy import quote_policy


COMPARISON_NOTE = "日線開盤回測與 09:30 即時報價模擬交易採用不同成交時點，不可直接對照。"


def execution_cost_policy(settings: Settings) -> dict:
    return {'fee_rate': settings.default_fee_rate, 'minimum_fee': 1,
            'tax_rate': settings.default_tax_rate, 'slippage_bps': 0,
            'fee_rounding': 'floor_per_fill_minimum_one', 'tax_rounding': 'floor_sell_only'}


def paper_execution_policy(settings: Settings) -> dict:
    return {
        "id": "paper_current_quote_v3", "version": 3,
        "quote_freshness": quote_policy(settings),
        "label": "執行當下報價成交（排程預設 09:30）",
        "execution_timing": "current_quote",
        **execution_cost_policy(settings),
        "comparison_note": COMPARISON_NOTE,
    }
