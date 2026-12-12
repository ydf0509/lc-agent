from decimal import Decimal

COUPONS: dict[str, dict[str, Decimal]] = {
    "SAVE50": {"threshold": Decimal("500"), "off": Decimal("50")},
    "SAVE100": {"threshold": Decimal("1000"), "off": Decimal("100")},
    "PCT10": {"percent": Decimal("0.10"), "cap": Decimal("80")},
}


def apply_coupon(amount: Decimal, code: str) -> Decimal:
    """按券码优惠，门槛以传入金额判断；未知券码抛 KeyError。"""
    rule = COUPONS[code]
    if "percent" in rule:
        return amount - min(amount * rule["percent"], rule["cap"])
    if amount >= rule["threshold"]:
        return amount - rule["off"]
    return amount
