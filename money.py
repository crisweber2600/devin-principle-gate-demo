"""Small arithmetic functions for amounts in cents."""


def subtotal_cents(line_totals: list[int]) -> int:
    return sum(line_totals)
