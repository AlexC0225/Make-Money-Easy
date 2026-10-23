from app.config import Settings


COMPARISON_NOTE = "日線開盤回測與 09:30 即時報價模擬交易採用不同成交時點，不可直接對照。"


def paper_execution_policy(settings: Settings) -> dict:
    return {
        "id": "paper_current_quote_legacy_v1", "version": 1,
        "label": "執行當下報價成交（排程預設 09:30）",
        "execution_timing": "current_quote",
        "fee_rate": settings.default_fee_rate, "tax_rate": settings.default_tax_rate,
        "comparison_note": COMPARISON_NOTE,
    }
