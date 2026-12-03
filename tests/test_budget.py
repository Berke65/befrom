"""Bütçe dağıtımı: tavan, oran ve tam adet."""

from decimal import Decimal

from src.portfolio.budget import BudgetCandidate, allocate, allocation_ratios, applied_stop


def _candidate(symbol: str, score: str, price: str = "100", asset_type: str = "stock") -> BudgetCandidate:
    return BudgetCandidate(
        symbol=symbol,
        asset_type=asset_type,
        score=Decimal(score),
        price=Decimal(price),
        atr=Decimal("8.65"),
    )


def test_single_asset_is_capped_at_25_percent() -> None:
    ratios = allocation_ratios({"THYAO.IS": Decimal("9")})
    assert ratios["THYAO.IS"] == Decimal("0.25")


def test_five_equal_scores_share_the_budget() -> None:
    scores = {f"S{i}": Decimal("5") for i in range(5)}
    ratios = allocation_ratios(scores)
    assert all(ratio == Decimal("0.2") for ratio in ratios.values())


def test_overflow_is_capped_and_not_forced_to_100_percent() -> None:
    ratios = allocation_ratios(
        {"A": Decimal("9"), "B": Decimal("5"), "C": Decimal("5")}
    )
    assert ratios == {
        "A": Decimal("0.25"),
        "B": Decimal("0.25"),
        "C": Decimal("0.25"),
    }


def test_stock_quantity_is_a_whole_lot_and_stop_uses_two_atr() -> None:
    result = allocate(
        [_candidate("THYAO.IS", "7", "285.50")],
        Decimal("50000"),
    )
    assert len(result) == 1
    item = result[0]
    assert item.quantity == Decimal("43")
    assert item.spent_try == Decimal("12276.50")
    assert item.stop_price == Decimal("268.20")
    assert Decimal("50000") - item.spent_try == Decimal("37723.50")


def test_coingecko_stop_is_eight_percent_below_the_price() -> None:
    stop, low_confidence = applied_stop(Decimal("100"), Decimal("80"), "coingecko")
    assert stop == Decimal("92")
    assert low_confidence is True
    stop, low_confidence = applied_stop(Decimal("100"), Decimal("80"), "binance")
    assert stop == Decimal("80")
    assert low_confidence is False


def test_crypto_quantity_keeps_decimals() -> None:
    result = allocate(
        [_candidate("BTC/TRY", "8", "1000000", asset_type="crypto")],
        Decimal("50000"),
    )
    item = result[0]
    assert item.quantity == Decimal("0.01250000")
    assert item.spent_try == Decimal("12500.00")


def test_only_top_five_are_funded_and_ties_break_by_symbol() -> None:
    candidates = [_candidate(symbol, "6", "10") for symbol in ["F", "E", "D", "C", "B", "A"]]
    result = allocate(candidates, Decimal("10000"))
    assert [item.symbol for item in result] == ["A", "B", "C", "D", "E"]
    assert sum(item.spent_try for item in result) <= Decimal("10000")
