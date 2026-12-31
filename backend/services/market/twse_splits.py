"""Verified TWSE split boundaries shared by backtest inputs and market references."""
from datetime import date


# TWSE 1140008401 and the fund's 2025-06-17 notice quote unadjusted prices.
ETF_0050_HALT = date(2025, 6, 11)
ETF_0050_RESUME = date(2025, 6, 18)
ETF_0050_FACTOR = 4


def unverified_split_reason(code: str, first_input: date, through: date, adjustment: str = 'unknown') -> str | None:
    """Include indicator warmup and any sessions valued at the last available close."""
    if code == '0050' and adjustment != 'adjusted' and first_input < ETF_0050_RESUME <= through:
        return (
            f'0050 於 {ETF_0050_RESUME} 一拆四。暖機或回測跨越分割日，無法確認價格已還原，'
            '可能算錯持股市值、買賣訊號與持有基準。請將結束日設在 2025-06-10 或更早，'
            f'或延後開始日，讓暖機日線也從 {ETF_0050_RESUME} 或之後開始。'
        )
    return None
