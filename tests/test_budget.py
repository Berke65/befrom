"""Bütçe dağıtımı: tavan, oran ve tam adet."""

from decimal import Decimal

from src.portfolio.budget import (
    BudgetCandidate,
    Holding,
    allocate,
    allocation_ratios,
    applied_stop,
    available_budget,
    budget_notice,
    concentrated_symbols,
    max_ratio_for,
)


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


def test_an_empty_portfolio_uses_the_full_class_share() -> None:
    pool = Decimal("13000")
    assert available_budget(pool, "stock", []) == Decimal("7800.00")
    assert available_budget(pool, "crypto", []) == Decimal("3250.00")
    assert available_budget(pool, "commodity", []) == Decimal("1950.00")
    assert "7.800" in budget_notice(pool)
    assert "3.250" in budget_notice(pool)
    assert "1.950" in budget_notice(pool)


def test_one_name_cannot_exceed_a_quarter_of_the_pool() -> None:
    pool = Decimal("13000")
    sleeve = available_budget(pool, "stock", [])
    result = allocate(
        [_candidate("THYAO.IS", "9", "10")],
        sleeve,
        max_ratio=max_ratio_for(pool, sleeve),
    )
    assert result[0].spent_try <= Decimal("3250.00")
    silver = available_budget(pool, "commodity", [])
    assert max_ratio_for(pool, silver) == Decimal("1")


def test_a_concentrated_holding_is_blocked_and_an_empty_book_is_not() -> None:
    heavy = Holding("THYAO.IS", "stock", Decimal("4000"), Decimal("25"))
    assert concentrated_symbols([heavy]) == {"THYAO.IS"}
    assert concentrated_symbols([]) == set()
    room = available_budget(Decimal("13000"), "stock", [heavy])
    assert room == Decimal("3800.00")
