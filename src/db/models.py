"""Faz 1 tabloları. Zaman damgaları UTC, mum tarihi İstanbul seans günüdür."""

from __future__ import annotations

import enum
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    pass


class AssetType(str, enum.Enum):  # noqa: UP042
    stock = "stock"
    crypto = "crypto"
    commodity = "commodity"


def _asset_type_enum() -> Enum:
    return Enum(
        AssetType,
        name="asset_type",
        native_enum=True,
        values_callable=lambda enum_cls: [item.value for item in enum_cls],
    )


class Asset(Base):
    __tablename__ = "assets"
    __table_args__ = (Index("ix_assets_type_active", "asset_type", "is_active"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(32), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    asset_type: Mapped[AssetType] = mapped_column(_asset_type_enum(), nullable=False)
    is_bist30: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_bist100: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    is_benchmark: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    prices: Mapped[list[PriceHistory]] = relationship(back_populates="asset")
    signals: Mapped[list[Signal]] = relationship(back_populates="asset")


class PriceHistory(Base):
    """Günlük mum. date, Europe/Istanbul takvim günüdür; saat içermez."""

    __tablename__ = "price_history"

    asset_id: Mapped[int] = mapped_column(
        ForeignKey("assets.id", ondelete="CASCADE"), primary_key=True
    )
    date: Mapped[date] = mapped_column(Date, primary_key=True)
    open: Mapped[Decimal] = mapped_column(Numeric(20, 8), nullable=False)
    high: Mapped[Decimal] = mapped_column(Numeric(20, 8), nullable=False)
    low: Mapped[Decimal] = mapped_column(Numeric(20, 8), nullable=False)
    close: Mapped[Decimal] = mapped_column(Numeric(20, 8), nullable=False)
    volume: Mapped[Decimal] = mapped_column(Numeric(24, 4), nullable=False)
    first_seen_close: Mapped[Decimal | None] = mapped_column(Numeric(20, 8))
    first_seen_volume: Mapped[Decimal | None] = mapped_column(Numeric(24, 4))
    source: Mapped[str | None] = mapped_column(String(16))

    asset: Mapped[Asset] = relationship(back_populates="prices")


class RuleWeight(Base):
    __tablename__ = "rule_weights"
    __table_args__ = (
        UniqueConstraint("rule_name", "asset_type", name="uq_rule_weights_rule_type"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    rule_name: Mapped[str] = mapped_column(String(64), nullable=False)
    asset_type: Mapped[AssetType] = mapped_column(_asset_type_enum(), nullable=False)
    weight: Mapped[Decimal] = mapped_column(Numeric(6, 2), nullable=False)
    hit_rate: Mapped[Decimal | None] = mapped_column(Numeric(7, 4))
    sample_size: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class Signal(Base):
    __tablename__ = "signals"
    __table_args__ = (
        UniqueConstraint("asset_id", "signal_date", name="uq_signals_asset_date"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    asset_id: Mapped[int] = mapped_column(ForeignKey("assets.id"), nullable=False)
    signal_date: Mapped[date] = mapped_column(Date, nullable=False)
    price: Mapped[Decimal] = mapped_column(Numeric(20, 8), nullable=False)
    total_score: Mapped[Decimal] = mapped_column(Numeric(6, 2), nullable=False)
    triggered_rules: Mapped[list] = mapped_column(JSONB, nullable=False)
    indicators_snapshot: Mapped[dict] = mapped_column(JSONB, nullable=False)
    suggested_amount_try: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    suggested_quantity: Mapped[Decimal] = mapped_column(Numeric(20, 8), nullable=False)
    suggested_stop_price: Mapped[Decimal] = mapped_column(Numeric(20, 8), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    # Ölçek çapası: [{date, close}] × 3 (src/evaluation/scale.py). İlk senkronda yazılır.
    scale_anchor: Mapped[list | None] = mapped_column(JSONB)

    asset: Mapped[Asset] = relationship(back_populates="signals")
    outcomes: Mapped[list[SignalOutcome]] = relationship(
        back_populates="signal", cascade="all, delete-orphan"
    )


class SignalOutcome(Base):
    __tablename__ = "signal_outcomes"
    __table_args__ = (
        UniqueConstraint("signal_id", "horizon_days", name="uq_outcomes_signal_horizon"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    signal_id: Mapped[int] = mapped_column(
        ForeignKey("signals.id", ondelete="CASCADE"), nullable=False
    )
    horizon_days: Mapped[int] = mapped_column(Integer, nullable=False)
    evaluated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    price_at_horizon: Mapped[Decimal] = mapped_column(Numeric(20, 8), nullable=False)
    return_pct: Mapped[Decimal] = mapped_column(Numeric(10, 4), nullable=False)
    max_gain_pct: Mapped[Decimal] = mapped_column(Numeric(10, 4), nullable=False)
    max_drawdown_pct: Mapped[Decimal] = mapped_column(Numeric(10, 4), nullable=False)
    benchmark_return_pct: Mapped[Decimal | None] = mapped_column(Numeric(10, 4))
    is_success: Mapped[bool] = mapped_column(Boolean, nullable=False)

    signal: Mapped[Signal] = relationship(back_populates="outcomes")


class SignalResult(Base):
    """Tek ölçüm tanımıyla sonuç (src/evaluation/measure.py).

    is_final=true satır resmi sonuçtur: gölge vadesi (hisse/gümüş 20 işlem günü,
    kripto 30 takvim günü) ya da öncesindeki stop/gap çıkışı. "50-100 sonuç"
    kuralı, karne ve Faz 3 sayımları yalnız is_final=true satırları sayar.
    signal_outcomes eski tanımın (kapanıştan giriş, komisyonsuz) arşividir.
    """

    __tablename__ = "signal_results"
    __table_args__ = (
        CheckConstraint(
            "exit_reason IN ('horizon', 'stop', 'gap')",
            name="ck_signal_results_exit_reason",
        ),
    )

    signal_id: Mapped[int] = mapped_column(
        ForeignKey("signals.id", ondelete="CASCADE"), primary_key=True
    )
    horizon_days: Mapped[int] = mapped_column(Integer, primary_key=True)
    is_final: Mapped[bool] = mapped_column(Boolean, nullable=False)
    entry_date: Mapped[date] = mapped_column(Date, nullable=False)
    entry_price: Mapped[Decimal] = mapped_column(Numeric(20, 8), nullable=False)
    exit_date: Mapped[date] = mapped_column(Date, nullable=False)
    exit_price: Mapped[Decimal] = mapped_column(Numeric(20, 8), nullable=False)
    exit_reason: Mapped[str] = mapped_column(String(16), nullable=False)
    gross_return_pct: Mapped[Decimal] = mapped_column(Numeric(10, 4), nullable=False)
    net_return_pct: Mapped[Decimal] = mapped_column(Numeric(10, 4), nullable=False)
    net_pnl_try: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    max_gain_pct: Mapped[Decimal] = mapped_column(Numeric(10, 4), nullable=False)
    max_drawdown_pct: Mapped[Decimal] = mapped_column(Numeric(10, 4), nullable=False)
    benchmark_return_pct: Mapped[Decimal | None] = mapped_column(Numeric(10, 4))
    deposit_return_pct: Mapped[Decimal | None] = mapped_column(Numeric(10, 4))
    is_success: Mapped[bool] = mapped_column(Boolean, nullable=False)
    fee_rate: Mapped[Decimal] = mapped_column(Numeric(8, 6), nullable=False)
    calc_version: Mapped[int] = mapped_column(Integer, nullable=False)
    computed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class Setting(Base):
    """Tek satırlık ayar. Var olan değerin üzerine yazılmaz; stopaj ve seed burada durur."""

    __tablename__ = "settings"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[str] = mapped_column(Text, nullable=False)


class BenchmarkRate(Base):
    """Kıyas faizinin gözlem tarihi ve yıllık brüt oranı."""

    __tablename__ = "benchmark_rates"

    series: Mapped[str] = mapped_column(String(32), primary_key=True)
    observed_on: Mapped[date] = mapped_column(Date, primary_key=True)
    annual_rate: Mapped[Decimal] = mapped_column(Numeric(12, 6), nullable=False)


class PaperPosition(Base):
    """Karardan bağımsız sanal pozisyon. shadow sistem sinyali, random kıyas seçimidir."""

    __tablename__ = "paper_positions"
    __table_args__ = (
        CheckConstraint(
            "book IN ('shadow', 'random')",
            name="ck_paper_positions_book",
        ),
        CheckConstraint(
            "status IN ('waiting_entry', 'open', 'closed')",
            name="ck_paper_positions_status",
        ),
        CheckConstraint(
            "exit_reason IS NULL OR exit_reason IN ('gap', 'stop', 'horizon')",
            name="ck_paper_positions_exit_reason",
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    book: Mapped[str] = mapped_column(String(16), nullable=False)
    signal_id: Mapped[int | None] = mapped_column(ForeignKey("signals.id"))
    asset_id: Mapped[int] = mapped_column(ForeignKey("assets.id"), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    quantity: Mapped[Decimal] = mapped_column(Numeric(20, 8), nullable=False)
    stop_price: Mapped[Decimal] = mapped_column(Numeric(20, 8), nullable=False)
    signal_date: Mapped[date] = mapped_column(Date, nullable=False)
    entry_date: Mapped[date | None] = mapped_column(Date)
    entry_price: Mapped[Decimal | None] = mapped_column(Numeric(20, 8))
    exit_date: Mapped[date | None] = mapped_column(Date)
    exit_price: Mapped[Decimal | None] = mapped_column(Numeric(20, 8))
    exit_reason: Mapped[str | None] = mapped_column(String(16))
    # Türetilmiş alanlar (measure.mark_position). Açıksa son kapanış, kapanmışsa çıkış.
    mark_date: Mapped[date | None] = mapped_column(Date)
    mark_price: Mapped[Decimal | None] = mapped_column(Numeric(20, 8))
    max_high: Mapped[Decimal | None] = mapped_column(Numeric(20, 8))
    min_low: Mapped[Decimal | None] = mapped_column(Numeric(20, 8))
    fee_rate: Mapped[Decimal | None] = mapped_column(Numeric(8, 6))
    net_return_pct: Mapped[Decimal | None] = mapped_column(Numeric(10, 4))
    net_pnl_try: Mapped[Decimal | None] = mapped_column(Numeric(18, 2))
    benchmark_return_pct: Mapped[Decimal | None] = mapped_column(Numeric(10, 4))
    calc_version: Mapped[int | None] = mapped_column(Integer)
    closed_notified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Rastgele satırın ölçek çapası (gölgeninki signals.scale_anchor) ve uygulanan ölçek.
    scale_anchor: Mapped[list | None] = mapped_column(JSONB)
    scale_factor: Mapped[Decimal | None] = mapped_column(Numeric(12, 8))


class PaperSnapshot(Base):
    """Açık sanal pozisyonun gün sonu kapanışı."""

    __tablename__ = "paper_snapshots"

    position_id: Mapped[int] = mapped_column(
        ForeignKey("paper_positions.id", ondelete="CASCADE"), primary_key=True
    )
    snapshot_date: Mapped[date] = mapped_column(Date, primary_key=True)
    close: Mapped[Decimal] = mapped_column(Numeric(20, 8), nullable=False)


class RunLog(Base):
    __tablename__ = "run_logs"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    run_type: Mapped[str] = mapped_column(String(16), nullable=False)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    assets_scanned: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    signals_created: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    errors: Mapped[list] = mapped_column(JSONB, nullable=False)
    notes: Mapped[list | None] = mapped_column(JSONB)


class DataQualityIssue(Base):
    __tablename__ = "data_quality_issues"
    __table_args__ = (
        UniqueConstraint(
            "asset_id",
            "issue_date",
            "issue_type",
            name="uq_quality_asset_date_type",
        ),
        Index("ix_quality_asset_until", "asset_id", "excluded_until"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    asset_id: Mapped[int] = mapped_column(ForeignKey("assets.id"), nullable=False)
    issue_date: Mapped[date] = mapped_column(Date, nullable=False)
    issue_type: Mapped[str] = mapped_column(String(32), nullable=False)
    details: Mapped[dict] = mapped_column(JSONB, nullable=False)
    excluded_until: Mapped[date | None] = mapped_column(Date)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class Transaction(Base):
    """Alış, satış ve nakit hareketi. İptal edilen satır view'lara girmez."""

    __tablename__ = "transactions"
    __table_args__ = (
        CheckConstraint(
            "tx_type IN ('buy', 'sell', 'deposit', 'withdraw')",
            name="ck_transactions_tx_type",
        ),
        CheckConstraint("source IN ('button', 'manual')", name="ck_transactions_source"),
        Index("ix_transactions_asset_date", "asset_id", "tx_date", "created_at"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    tx_type: Mapped[str] = mapped_column(String(16), nullable=False)
    asset_id: Mapped[int | None] = mapped_column(ForeignKey("assets.id"))
    quantity: Mapped[Decimal] = mapped_column(Numeric(20, 8), nullable=False)
    price: Mapped[Decimal | None] = mapped_column(Numeric(20, 8))
    fee: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False, server_default="0")
    tx_date: Mapped[date] = mapped_column(Date, nullable=False)
    signal_id: Mapped[int | None] = mapped_column(ForeignKey("signals.id"))
    source: Mapped[str] = mapped_column(String(16), nullable=False)
    note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    is_cancelled: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")


class SignalDecision(Base):
    __tablename__ = "signal_decisions"
    __table_args__ = (
        CheckConstraint(
            "status IN ('pending', 'bought', 'bought_different', 'skipped', 'expired')",
            name="ck_signal_decisions_status",
        ),
    )

    signal_id: Mapped[int] = mapped_column(ForeignKey("signals.id"), primary_key=True)
    status: Mapped[str] = mapped_column(String(24), nullable=False)
    quantity: Mapped[Decimal | None] = mapped_column(Numeric(20, 8))
    price: Mapped[Decimal | None] = mapped_column(Numeric(20, 8))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    reminder_sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    telegram_message_id: Mapped[int | None] = mapped_column(BigInteger)
    transaction_id: Mapped[int | None] = mapped_column(ForeignKey("transactions.id"))


class ChatState(Base):
    __tablename__ = "chat_state"

    chat_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    state: Mapped[str] = mapped_column(String(32), nullable=False)
    payload: Mapped[dict] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class ProcessedUpdate(Base):
    __tablename__ = "processed_updates"

    update_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    processed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
