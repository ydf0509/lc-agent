from decimal import ROUND_HALF_UP, Decimal

from pricing.coupons import apply_coupon
from pricing.members import member_price

FREE_SHIPPING_THRESHOLD = Decimal("99")
SHIPPING_FEE = Decimal("12")


def calculate_total(subtotal: str | Decimal, level: str = "normal", coupon: str | None = None) -> Decimal:
    """计算应付金额：先用券，再打会员折扣，最后看运费。"""
    amount = Decimal(str(subtotal))
    if coupon:
        amount = apply_coupon(amount, coupon)
    amount = member_price(amount, level)
    if amount < FREE_SHIPPING_THRESHOLD:
        amount += SHIPPING_FEE
    return amount.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
