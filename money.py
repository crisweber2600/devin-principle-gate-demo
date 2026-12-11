"""Small arithmetic functions for amounts in cents."""


def subtotal_cents(line_totals: list[int]) -> int:
    return sum(line_totals)


def line_total_cents(unit_price_cents: int, quantity: int) -> int:
    return round(float(unit_price_cents) * quantity)
