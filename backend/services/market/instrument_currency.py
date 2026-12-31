"""Keep foreign-currency ETF listings out of the single-currency Taiwan ledger."""
import re


FOREIGN_ETF_REASON = '外幣加掛 ETF 暫不支援台幣行情、回測與模擬交易。'


def is_foreign_etf(code: str) -> bool:
    # TWSE dual-currency suffixes for ordinary, leveraged, inverse and bond ETFs.
    # https://www.twse.com.tw/zh/products/system/dual-etf/introduction.html
    return re.fullmatch(r'00[0-9]{3}[KMSC]', code.strip().upper()) is not None
