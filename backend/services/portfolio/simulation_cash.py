"""Read native-currency settlement balances only when starting a new study."""
from decimal import Decimal
from math import isclose
from typing import Literal

from backend.services.portfolio import personal_assets


CashScope = Literal['CCC', 'YA', 'both']


class CashChanged(Exception):
    """The client preview no longer agrees with the selected settlement balance."""


def personal_cash(scope: CashScope, currency: Literal['TWD', 'USD'], *, expected_cash: float | None = None) -> tuple[float, dict]:
    saved = personal_assets.read_assets()
    snapshot = saved['snapshot']
    if snapshot is None:
        raise personal_assets.AssetError('尚未匯入資產快照，請先匯入或手動輸入本金。')
    owners = personal_assets.OWNERS if scope == 'both' else (scope,)
    try:
        balances = [snapshot['summaries'][owner]['cash'][currency] for owner in owners]
        if any(type(value) not in (float, int) for value in balances):
            raise ValueError
        balance = sum(Decimal(str(value)) for value in balances)
    except (KeyError, TypeError, ValueError, ArithmeticError) as exc:
        raise personal_assets.AssetError(f'無法確認 {currency} 現金，請重新匯入或手動輸入本金。') from exc
    # The browser may have summed two numeric balances using binary floating point.
    if expected_cash is not None and balance.is_finite() and not isclose(
        float(balance), expected_cash, rel_tol=1e-15, abs_tol=1e-9,
    ):
        raise CashChanged(f'{currency} 可用現金已變更，請重新讀取資產並重新確認模擬本金。')
    if not balance.is_finite() or not 0 < balance <= (1e9 if currency == 'USD' else 1e12):
        raise personal_assets.AssetError(f'{currency} 可用現金不足或超出範圍，請核對資產或手動輸入本金。')
    return float(balance), dict(scope=scope, currency=currency, imported_at=snapshot['imported_at'],
                                sheet_modified_at=snapshot['sheet_modified_at'], stale=saved['stale'])


def visible_study(db, request_column):
    """A password session cannot read a local cash study, including the owner's own history."""
    return True if db.info.get('local_personal_mode') else request_column['cash_source'].as_string().is_(None)
