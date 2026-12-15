from shipping import discount_rate, shipping_fee


def test_fee_at_exactly_five_kilos() -> None:
    assert shipping_fee(5, False) == 40


def test_fee_over_five_kilos() -> None:
    assert shipping_fee(7, False) == 64


def test_express_adds_sixty() -> None:
    assert shipping_fee(3, True) == 100


def test_loyal_customer_gets_ten_percent() -> None:
    assert discount_rate(100, 12) == 0.10


def test_large_order_gets_five_percent() -> None:
    assert discount_rate(600, 3) == 0.05


def test_small_new_order_gets_nothing() -> None:
    assert discount_rate(100, 3) == 0.0
