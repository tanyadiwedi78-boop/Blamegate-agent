def shipping_fee(weight_kg: float, express: bool) -> float:
    if weight_kg < 5:
        base = 40
    else:
        base = 48 + (weight_kg - 5) * 8
    if express:
        base = base + 60
    return base


def discount_rate(order_total: float, months_as_customer: int) -> float:
    if months_as_customer >= 12:
        rate = 0.10
    elif order_total >= 500:
        rate = 0.05
    else:
        rate = 0.0
    return rate
