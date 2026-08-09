from decimal import Decimal

from tradepulse_runtime.execution_engine.matching import (
    apply_buy,
    apply_sell,
    validate_quantity,
)


def test_crypto_quantity_must_be_positive():
    assert validate_quantity("CRYPTO", Decimal("0")) == "quantity must be positive"
    assert validate_quantity("CRYPTO", Decimal("-1")) == "quantity must be positive"
    assert validate_quantity("CRYPTO", Decimal("0.001")) is None


def test_cn_stock_lot_size():
    assert (
        validate_quantity("CN_STOCK", Decimal("50"))
        == "CN_STOCK quantity must be a positive multiple of 100"
    )
    assert validate_quantity("CN_STOCK", Decimal("100")) is None
    assert validate_quantity("CN_STOCK", Decimal("300")) is None


def test_buy_insufficient_cash():
    state, reason = apply_buy(
        Decimal("100"),
        Decimal("0"),
        Decimal("0"),
        Decimal("1"),
        Decimal("200"),
        asset_class="CRYPTO",
    )
    assert state is None
    assert reason == "insufficient cash"


def test_buy_opens_position():
    state, reason = apply_buy(
        Decimal("1000"),
        Decimal("0"),
        Decimal("0"),
        Decimal("0.5"),
        Decimal("100"),
        asset_class="CRYPTO",
    )
    assert reason is None
    assert state is not None
    assert state.cash == Decimal("950")
    assert state.position.quantity == Decimal("0.5")
    assert state.position.avg_price == Decimal("100")


def test_buy_weighted_average():
    state, reason = apply_buy(
        Decimal("10000"),
        Decimal("10"),
        Decimal("100"),
        Decimal("5"),
        Decimal("120"),
        asset_class="CRYPTO",
    )
    assert reason is None
    assert state is not None
    assert state.position.quantity == Decimal("15")
    expected_avg = (Decimal("10") * Decimal("100") + Decimal("5") * Decimal("120")) / Decimal(
        "15"
    )
    assert state.position.avg_price == expected_avg
    assert state.cash == Decimal("10000") - Decimal("5") * Decimal("120")


def test_sell_insufficient_position():
    state, reason = apply_sell(
        Decimal("1000"),
        Decimal("0.1"),
        Decimal("100"),
        Decimal("0.2"),
        Decimal("110"),
        asset_class="CRYPTO",
    )
    assert state is None
    assert reason == "insufficient position"


def test_sell_partial_and_full():
    partial, reason = apply_sell(
        Decimal("0"),
        Decimal("2"),
        Decimal("50"),
        Decimal("0.5"),
        Decimal("60"),
        asset_class="CRYPTO",
    )
    assert reason is None
    assert partial is not None
    assert partial.cash == Decimal("30")
    assert partial.position.quantity == Decimal("1.5")
    assert partial.position.avg_price == Decimal("50")

    full, reason = apply_sell(
        partial.cash,
        partial.position.quantity,
        partial.position.avg_price,
        Decimal("1.5"),
        Decimal("70"),
        asset_class="CRYPTO",
    )
    assert reason is None
    assert full is not None
    assert full.cash == Decimal("30") + Decimal("1.5") * Decimal("70")
    assert full.position.quantity == Decimal("0")
    assert full.position.avg_price == Decimal("0")


def test_cn_stock_buy_rejects_invalid_lot():
    state, reason = apply_buy(
        Decimal("10000"),
        Decimal("0"),
        Decimal("0"),
        Decimal("50"),
        Decimal("10"),
        asset_class="CN_STOCK",
    )
    assert state is None
    assert reason is not None
    assert "100" in reason
