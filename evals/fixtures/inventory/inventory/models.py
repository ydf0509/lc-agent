from typing import TypedDict


class Item(TypedDict):
    sku: str
    name: str
    quantity: int
    unit_price: str  # 以字符串保存的金额，例如 "19.90"


SAMPLE_ITEMS: list[Item] = [
    {"sku": "A-001", "name": "数据线", "quantity": 120, "unit_price": "19.90"},
    {"sku": "A-002", "name": "充电头", "quantity": 35, "unit_price": "49.00"},
    {"sku": "B-010", "name": "移动电源", "quantity": 8, "unit_price": "129.99"},
]
