from math import floor


def calculate_fee(amount: float, fee_rate: float) -> int:
    return max(floor(amount * fee_rate), 1)


def calculate_tax(amount: float, tax_rate: float) -> int:
    return floor(amount * tax_rate)


def calculate_buy_cost(price: float, quantity: int, fee_rate: float) -> float:
    amount = price * quantity
    return amount + calculate_fee(amount, fee_rate)
