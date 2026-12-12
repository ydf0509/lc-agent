from decimal import Decimal

MEMBER_RATES: dict[str, Decimal] = {
    "normal": Decimal("1.00"),
    "silver": Decimal("0.95"),
    "gold": Decimal("0.90"),
    "platinum": Decimal("0.85"),
}


def member_price(amount: Decimal, level: str) -> Decimal:
    return amount * MEMBER_RATES[level]
