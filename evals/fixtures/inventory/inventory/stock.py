from inventory.models import Item


def restock(items: list[Item], sku: str, amount: int) -> Item:
    """给指定 SKU 补货，返回更新后的商品；SKU 不存在抛 KeyError，amount 必须为正数。"""
    if amount <= 0:
        raise ValueError("amount must be positive")
    for item in items:
        if item["sku"] == sku:
            item["quantity"] += amount
            return item
    raise KeyError(sku)
