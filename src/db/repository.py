"""Tüm kalıcı okuma ve yazma bu katmandan geçer."""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal

from sqlalchemy import and_, case, select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session, selectinload

from src.data.types import Candle
from src.db.models import (
    Asset,
    AssetType,
    DataQualityIssue,
    PaperPosition,
    PaperSnapshot,
    PriceHistory,
    RuleWeight,
    RunLog,
    Signal,
    SignalDecision,
    SignalOutcome,
    SignalResult,
    Transaction,
)
from src.portfolio.guards import assert_sell_fits

_PRICE_CHUNK = 500


def utcnow() -> datetime:
    return datetime.now(UTC)


def _dec(value: object) -> Decimal | None:
    return None if value is None else Decimal(value)


def asset_type_value(asset_type: AssetType | str) -> str:
    if isinstance(asset_type, AssetType):
        return asset_type.value
    return str(asset_type)


class Repository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def upsert_asset(
        self,
        *,
        symbol: str,
        name: str,
        asset_type: AssetType,
        is_bist30: bool,
        is_bist100: bool,
        is_active: bool,
        is_benchmark: bool,
    ) -> Asset:
        existing = self.session.scalar(select(Asset).where(Asset.symbol == symbol))
        if existing is not None:
            existing.name = name
            existing.asset_type = asset_type
            existing.is_bist30 = is_bist30
            existing.is_bist100 = is_bist100
            existing.is_active = is_active
            existing.is_benchmark = is_benchmark
            return existing
        asset = Asset(
            symbol=symbol,
            name=name,
            asset_type=asset_type,
            is_bist30=is_bist30,
            is_bist100=is_bist100,
            is_active=is_active,
            is_benchmark=is_benchmark,
            created_at=utcnow(),
        )
        self.session.add(asset)
        self.session.flush()
        return asset

    def list_active(self, asset_types: list[str]) -> list[Asset]:
        types = [AssetType(value) for value in asset_types]
        stmt = (
            select(Asset)
            .where(Asset.is_active.is_(True), Asset.asset_type.in_(types))
            .order_by(Asset.symbol)
        )
        return list(self.session.scalars(stmt).all())

    def list_benchmarks(self) -> list[Asset]:
        stmt = select(Asset).where(Asset.is_benchmark.is_(True)).order_by(Asset.symbol)
        return list(self.session.scalars(stmt).all())

    def get_by_symbol(self, symbol: str) -> Asset | None:
        return self.session.scalar(select(Asset).where(Asset.symbol == symbol))

    def get_by_ids(self, asset_ids: list[int]) -> list[Asset]:
        if not asset_ids:
            return []
        stmt = select(Asset).where(Asset.id.in_(asset_ids)).order_by(Asset.symbol)
        return list(self.session.scalars(stmt).all())

    def ensure_rule_weight(
        self, rule_name: str, asset_type: AssetType, weight: Decimal
    ) -> None:
        """Var olan satırı değiştirmez. Faz 3 güncellemeleri korunur."""
        stmt = select(RuleWeight.id).where(
            RuleWeight.rule_name == rule_name,
            RuleWeight.asset_type == asset_type,
        )
        if self.session.scalar(stmt) is not None:
            return
        self.session.add(
            RuleWeight(
                rule_name=rule_name,
                asset_type=asset_type,
                weight=weight,
                hit_rate=None,
                sample_size=0,
                updated_at=utcnow(),
            )
        )

    def get_weights(self, asset_type: str) -> dict[str, Decimal]:
        stmt = select(RuleWeight).where(RuleWeight.asset_type == AssetType(asset_type))
        rows = self.session.scalars(stmt).all()
        return {row.rule_name: Decimal(row.weight) for row in rows}

    def upsert_prices(self, asset_id: int, candles: list[Candle]) -> int:
        if not candles:
            return 0
        table = PriceHistory.__table__
        for start in range(0, len(candles), _PRICE_CHUNK):
            chunk = candles[start : start + _PRICE_CHUNK]
            rows = [
                {
                    "asset_id": asset_id,
                    "date": candle.date,
                    "open": candle.open,
                    "high": candle.high,
                    "low": candle.low,
                    "close": candle.close,
                    "volume": candle.volume,
                    "first_seen_close": candle.close,
                    "first_seen_volume": candle.volume,
                    "source": candle.source or None,
                }
                for candle in chunk
            ]
            stmt = pg_insert(table).values(rows)
            stmt = stmt.on_conflict_do_update(
                index_elements=["asset_id", "date"],
                set_={
                    "open": stmt.excluded.open,
                    "high": stmt.excluded.high,
                    "low": stmt.excluded.low,
                    "close": stmt.excluded.close,
                    "volume": stmt.excluded.volume,
                    "source": stmt.excluded.source,
                },
            )
            self.session.execute(stmt)
        return len(candles)

    def get_prices(self, asset_id: int) -> list[Candle]:
        stmt = (
            select(PriceHistory)
            .where(PriceHistory.asset_id == asset_id)
            .order_by(PriceHistory.date)
        )
        rows = self.session.scalars(stmt).all()
        return [
            Candle(
                date=row.date,
                open=Decimal(row.open),
                high=Decimal(row.high),
                low=Decimal(row.low),
                close=Decimal(row.close),
                volume=Decimal(row.volume),
                source=row.source or "",
            )
            for row in rows
        ]

    def has_recent_signal(self, asset_id: int, since: date) -> bool:
        stmt = (
            select(Signal.id)
            .where(Signal.asset_id == asset_id, Signal.signal_date >= since)
            .limit(1)
        )
        return self.session.scalar(stmt) is not None

    def create_signal(
        self,
        *,
        asset_id: int,
        signal_date: date,
        price: Decimal,
        total_score: Decimal,
        triggered_rules: list[dict],
        indicators_snapshot: dict,
        suggested_amount_try: Decimal,
        suggested_quantity: Decimal,
        suggested_stop_price: Decimal,
    ) -> int | None:
        """Aynı gün tekrar yazılmaz. Yeni satırın kimliğini döndürür."""
        table = Signal.__table__
        stmt = (
            pg_insert(table)
            .values(
                asset_id=asset_id,
                signal_date=signal_date,
                price=price,
                total_score=total_score,
                triggered_rules=triggered_rules,
                indicators_snapshot=indicators_snapshot,
                suggested_amount_try=suggested_amount_try,
                suggested_quantity=suggested_quantity,
                suggested_stop_price=suggested_stop_price,
                created_at=utcnow(),
            )
            .on_conflict_do_nothing(index_elements=["asset_id", "signal_date"])
            .returning(table.c.id)
        )
        return self.session.execute(stmt).scalar_one_or_none()

    def open_pending_decision(self, signal_id: int) -> None:
        table = SignalDecision.__table__
        self.session.execute(pg_insert(table).values(signal_id=signal_id, status="pending"))

    def ensure_decisions(self) -> list[int]:
        """Karar satırı olmayan sinyale pending satırı açar (karar özelliği öncesi
        sinyaller, örn. 03.12 AHGAZ). Süre kuralı sonra Python'da uygulanır.
        Yalnız eksik satırı ekler; ikinci çağrı bir şey yapmaz."""
        rows = self.session.execute(
            text(
                """
                INSERT INTO signal_decisions (signal_id, status)
                SELECT s.id, 'pending'
                FROM signals s
                WHERE NOT EXISTS (
                    SELECT 1 FROM signal_decisions d WHERE d.signal_id = s.id
                )
                ON CONFLICT (signal_id) DO NOTHING
                RETURNING signal_id
                """
            )
        ).scalars().all()
        return sorted(int(value) for value in rows)

    def set_decision_message(self, signal_id: int, message_id: int) -> None:
        decision = self.session.get(SignalDecision, signal_id)
        if decision is not None:
            decision.telegram_message_id = message_id

    def list_pending_decisions(self) -> list[tuple[SignalDecision, Signal]]:
        stmt = (
            select(SignalDecision, Signal)
            .join(Signal, Signal.id == SignalDecision.signal_id)
            .where(SignalDecision.status == "pending")
            .options(selectinload(Signal.asset))
            .order_by(Signal.signal_date, Signal.id)
        )
        return list(self.session.execute(stmt).all())

    def expire_decision(self, signal_id: int) -> None:
        decision = self.session.get(SignalDecision, signal_id)
        if decision is not None and decision.status == "pending":
            decision.status = "expired"
            decision.decided_at = utcnow()

    def list_expired_decisions(self) -> list[tuple[SignalDecision, Signal]]:
        stmt = (
            select(SignalDecision, Signal)
            .join(Signal, Signal.id == SignalDecision.signal_id)
            .where(SignalDecision.status == "expired")
            .options(selectinload(Signal.asset))
            .order_by(Signal.signal_date, Signal.id)
        )
        return list(self.session.execute(stmt).all())

    def clear_decision_message(self, signal_id: int) -> None:
        decision = self.session.get(SignalDecision, signal_id)
        if decision is not None:
            decision.telegram_message_id = None

    def mark_reminder_sent(self, signal_id: int, when: datetime) -> None:
        decision = self.session.get(SignalDecision, signal_id)
        if decision is not None and decision.reminder_sent_at is None:
            decision.reminder_sent_at = when

    def portfolio_inconsistencies(self) -> list[tuple[str, str]]:
        """Fazla satış view'da kısılır; burada görünür kalır."""
        rows = self.session.execute(
            text(
                """
                SELECT DISTINCT a.symbol, a.asset_type::text AS asset_type
                FROM v_trade_ledger l
                JOIN assets a ON a.id = l.asset_id
                WHERE l.tx_type = 'sell'
                  AND l.sold_qty < l.quantity
                ORDER BY a.symbol
                """
            )
        ).all()
        return [(row.symbol, row.asset_type) for row in rows]

    def position_values(self) -> list:
        from src.portfolio.budget import Holding

        rows = self.session.execute(
            text(
                """
                SELECT symbol, asset_type, market_value, portfolio_pct
                FROM v_positions
                """
            )
        ).all()
        holdings = []
        for symbol, asset_type, market_value, portfolio_pct in rows:
            value = Decimal("0") if market_value is None else Decimal(market_value)
            share = None if portfolio_pct is None else Decimal(portfolio_pct)
            holdings.append(Holding(symbol, asset_type, value, share))
        return holdings

    def held_quantity(self, asset_id: int) -> Decimal:
        value = self.session.execute(
            text("SELECT quantity FROM v_positions WHERE asset_id = :asset_id"),
            {"asset_id": asset_id},
        ).scalar_one_or_none()
        if value is None:
            return Decimal("0")
        return Decimal(value)

    def record_sell(
        self,
        *,
        asset_id: int,
        quantity: Decimal,
        price: Decimal,
        tx_date: date,
        source: str,
        fee: Decimal = Decimal("0"),
        signal_id: int | None = None,
        note: str | None = None,
    ) -> int:
        assert_sell_fits(self.held_quantity(asset_id), quantity)
        row = Transaction(
            tx_type="sell",
            asset_id=asset_id,
            quantity=quantity,
            price=price,
            fee=fee,
            tx_date=tx_date,
            signal_id=signal_id,
            source=source,
            note=note,
        )
        self.session.add(row)
        self.session.flush()
        return int(row.id)

    def list_paper(self, book: str) -> list:
        from src.portfolio.shadow import PaperState

        stmt = (
            select(PaperPosition, Asset.symbol, Asset.asset_type)
            .join(Asset, Asset.id == PaperPosition.asset_id)
            .where(PaperPosition.book == book)
            .order_by(PaperPosition.signal_date, PaperPosition.id)
        )
        rows = []
        for position, symbol, asset_type in self.session.execute(stmt).all():
            rows.append(
                PaperState(
                    book=position.book,
                    signal_id=None if position.signal_id is None else int(position.signal_id),
                    asset_id=int(position.asset_id),
                    asset_type=asset_type_value(asset_type),
                    symbol=symbol,
                    quantity=Decimal(position.quantity),
                    stop_price=Decimal(position.stop_price),
                    signal_date=position.signal_date,
                    status=position.status,
                    entry_date=position.entry_date,
                    entry_price=None if position.entry_price is None else Decimal(position.entry_price),
                    exit_date=position.exit_date,
                    exit_price=None if position.exit_price is None else Decimal(position.exit_price),
                    exit_reason=position.exit_reason,
                    position_id=int(position.id),
                    fee_rate=None if position.fee_rate is None else Decimal(position.fee_rate),
                    calc_version=position.calc_version,
                    scale_anchor=position.scale_anchor,
                )
            )
        return rows

    def save_paper(self, state) -> int:
        if state.book == "shadow":
            match = (
                PaperPosition.book == "shadow",
                PaperPosition.signal_id == state.signal_id,
            )
        else:
            match = (
                PaperPosition.book == state.book,
                PaperPosition.asset_id == state.asset_id,
                PaperPosition.signal_date == state.signal_date,
            )
        row = self.session.scalar(select(PaperPosition).where(*match))
        # Kapanmış satır da güncellenir: yürüyüş her koşuda öneri ölçeğindeki
        # mumlarla yeniden yapılır (scale.py); saf ölçeklemede sonuç değişmez.
        if row is None:
            row = PaperPosition(
                book=state.book,
                signal_id=state.signal_id,
                asset_id=state.asset_id,
                status=state.status,
                quantity=state.quantity,
                stop_price=state.stop_price,
                signal_date=state.signal_date,
            )
            self.session.add(row)
        row.status = state.status
        row.quantity = state.quantity
        row.stop_price = state.stop_price
        row.entry_date = state.entry_date
        row.entry_price = state.entry_price
        row.exit_date = state.exit_date
        row.exit_price = state.exit_price
        row.exit_reason = state.exit_reason
        self.session.flush()
        return int(row.id)

    def save_paper_marks(self, position_id: int, mark) -> None:
        """Türetilmiş alanlar; kapanmış satırda da yazılır, yürüyüş alanlarına dokunmaz."""
        row = self.session.get(PaperPosition, position_id)
        if row is None:
            return
        row.mark_date = mark.mark_date
        row.mark_price = mark.mark_price
        row.max_high = mark.max_high
        row.min_low = mark.min_low
        row.fee_rate = mark.fee_rate
        row.net_return_pct = mark.net_return_pct
        row.net_pnl_try = mark.net_pnl_try
        row.benchmark_return_pct = mark.benchmark_return_pct
        row.calc_version = mark.calc_version
        row.scale_factor = mark.scale_factor
        self.session.flush()

    def set_signal_anchor(self, signal_id: int, anchor: list[dict]) -> None:
        row = self.session.get(Signal, signal_id)
        if row is not None and not row.scale_anchor:
            row.scale_anchor = anchor
            self.session.flush()

    def set_paper_anchor(self, position_id: int, anchor: list[dict]) -> None:
        row = self.session.get(PaperPosition, position_id)
        if row is not None and not row.scale_anchor:
            row.scale_anchor = anchor
            self.session.flush()

    def first_seen_close(self, asset_id: int, day: date) -> Decimal | None:
        value = self.session.scalar(
            select(PriceHistory.first_seen_close).where(
                PriceHistory.asset_id == asset_id, PriceHistory.date == day
            )
        )
        return None if value is None else Decimal(value)

    def list_scale_issues(self, since: date) -> list[tuple[int, str, str, str, date, dict]]:
        """price_rescale/price_revision kayıtları: (asset_id, sembol, tür, kayıt, gün, ayrıntı)."""
        rows = self.session.execute(
            select(
                DataQualityIssue.asset_id,
                Asset.symbol,
                Asset.asset_type,
                DataQualityIssue.issue_type,
                DataQualityIssue.issue_date,
                DataQualityIssue.details,
            )
            .join(Asset, Asset.id == DataQualityIssue.asset_id)
            .where(
                DataQualityIssue.issue_date >= since,
                DataQualityIssue.issue_type.in_(["price_rescale", "price_revision"]),
            )
            .order_by(DataQualityIssue.issue_date, Asset.symbol, DataQualityIssue.issue_type)
        ).all()
        return [
            (int(asset_id), symbol, asset_type_value(kind), issue_type, issue_day, dict(details or {}))
            for asset_id, symbol, kind, issue_type, issue_day, details in rows
        ]

    def list_break_issues(self) -> list[tuple[int, str, str, date, dict]]:
        """price_break kayıtları (bölünme dilimi): (asset_id, sembol, tür, kırılma günü, ayrıntı).
        Tarih sınırı yok; açık pozisyon uyarısı tekrarı mark_notice_once ile önler."""
        rows = self.session.execute(
            select(
                DataQualityIssue.asset_id,
                Asset.symbol,
                Asset.asset_type,
                DataQualityIssue.issue_date,
                DataQualityIssue.details,
            )
            .join(Asset, Asset.id == DataQualityIssue.asset_id)
            .where(DataQualityIssue.issue_type == "price_break")
            .order_by(DataQualityIssue.issue_date, Asset.symbol)
        ).all()
        return [
            (int(asset_id), symbol, asset_type_value(kind), issue_day, dict(details or {}))
            for asset_id, symbol, kind, issue_day, details in rows
        ]

    def tracked_asset_ids(self) -> set[int]:
        """Gölge, rastgele ya da sonuç satırı olan varlıklar (ölçek uyarısı için)."""
        rows = self.session.execute(
            text(
                """
                SELECT asset_id FROM signals
                UNION
                SELECT asset_id FROM paper_positions
                """
            )
        ).scalars().all()
        return {int(value) for value in rows}

    def save_paper_snapshot(self, position_id: int, day: date, close: Decimal) -> None:
        table = PaperSnapshot.__table__
        stmt = pg_insert(table).values(
            position_id=position_id,
            snapshot_date=day,
            close=close,
        )
        stmt = stmt.on_conflict_do_update(
            index_elements=["position_id", "snapshot_date"],
            set_={"close": stmt.excluded.close},
        )
        self.session.execute(stmt)

    def get_setting(self, key: str) -> str | None:
        from src.db.models import Setting

        return self.session.scalar(select(Setting.value).where(Setting.key == key))

    def ensure_setting(self, key: str, value: str) -> str:
        from src.db.models import Setting

        current = self.get_setting(key)
        if current is not None:
            return current
        self.session.add(Setting(key=key, value=value))
        self.session.flush()
        return value

    def set_setting(self, key: str, value: str) -> None:
        from src.db.models import Setting

        row = self.session.get(Setting, key)
        if row is None:
            self.session.add(Setting(key=key, value=value))
        else:
            row.value = value
        self.session.flush()

    def mark_notice_once(self, key: str, day: str) -> bool:
        if self.get_setting(key) == day:
            return False
        self.set_setting(key, day)
        return True

    def replace_rates(self, series: str, rows: list[tuple[date, Decimal]]) -> None:
        from src.db.models import BenchmarkRate

        table = BenchmarkRate.__table__
        if not rows:
            return
        values = [
            {"series": series, "observed_on": day, "annual_rate": rate} for day, rate in rows
        ]
        for start in range(0, len(values), _PRICE_CHUNK):
            chunk = values[start : start + _PRICE_CHUNK]
            stmt = pg_insert(table).values(chunk)
            stmt = stmt.on_conflict_do_update(
                index_elements=["series", "observed_on"],
                set_={"annual_rate": stmt.excluded.annual_rate},
            )
            self.session.execute(stmt)

    def list_rates(self, series: str) -> list[tuple[date, Decimal]]:
        from src.db.models import BenchmarkRate

        stmt = (
            select(BenchmarkRate.observed_on, BenchmarkRate.annual_rate)
            .where(BenchmarkRate.series == series)
            .order_by(BenchmarkRate.observed_on)
        )
        return [(day, Decimal(rate)) for day, rate in self.session.execute(stmt).all()]

    def list_tracking(self, asset_types: list[str], exclude_ids: list[int]) -> list:
        """Takip bloğu: kapanmamış gölge (ya da henüz gölgesi yok), en yeni önce.

        Yalnız v_signal_tracking okunur; rakamlar öneri ölçeğindedir.
        """
        from src.notify.tracking import TrackingRow

        rows = self.session.execute(
            text(
                """
                SELECT
                    t.signal_id, a.id AS asset_id, t.symbol, t.asset_type,
                    t.signal_date, t.signal_price, t.suggested_quantity,
                    t.suggested_stop_price, t.decision_status, t.shadow_status,
                    t.entry_date, t.entry_price, t.mark_date, t.mark_price,
                    t.net_return_pct, t.net_pnl_try, t.stop_distance_pct,
                    t.scale_factor, t.last_raw_close, t.last_raw_close_date
                FROM v_signal_tracking t
                JOIN assets a ON a.symbol = t.symbol
                WHERE t.asset_type = ANY(CAST(:types AS text[]))
                  AND (t.shadow_status IS NULL OR t.shadow_status IN ('waiting_entry', 'open'))
                  AND NOT (t.signal_id = ANY(CAST(:exclude AS bigint[])))
                ORDER BY t.signal_date DESC, t.signal_id DESC
                """
            ),
            {"types": list(asset_types), "exclude": [int(item) for item in exclude_ids]},
        ).all()
        return [
            TrackingRow(
                signal_id=int(row.signal_id),
                asset_id=int(row.asset_id),
                symbol=row.symbol,
                asset_type=row.asset_type,
                signal_date=row.signal_date,
                signal_price=Decimal(row.signal_price),
                suggested_quantity=Decimal(row.suggested_quantity),
                stop_price=Decimal(row.suggested_stop_price),
                decision_status=row.decision_status,
                shadow_status=row.shadow_status,
                entry_date=row.entry_date,
                entry_price=_dec(row.entry_price),
                mark_date=row.mark_date,
                mark_price=_dec(row.mark_price),
                net_return_pct=_dec(row.net_return_pct),
                net_pnl_try=_dec(row.net_pnl_try),
                stop_distance_pct=_dec(row.stop_distance_pct),
                scale_factor=_dec(row.scale_factor),
                last_raw_close=_dec(row.last_raw_close),
                last_raw_close_date=row.last_raw_close_date,
            )
            for row in rows
        ]

    def real_positions(self, asset_ids: list[int]) -> dict:
        """Gerçek portföy (v_positions, gerçek ölçek). Gölge rakamlarına karışmaz."""
        from src.notify.tracking import RealPosition

        if not asset_ids:
            return {}
        rows = self.session.execute(
            text(
                """
                SELECT asset_id, quantity, avg_cost, last_close, last_close_date,
                       unrealized_pnl, unrealized_pnl_pct
                FROM v_positions
                WHERE asset_id = ANY(CAST(:ids AS bigint[]))
                """
            ),
            {"ids": [int(item) for item in asset_ids]},
        ).all()
        return {
            int(row.asset_id): RealPosition(
                asset_id=int(row.asset_id),
                quantity=Decimal(row.quantity),
                avg_cost=Decimal(row.avg_cost),
                last_close=_dec(row.last_close),
                last_close_date=row.last_close_date,
                unrealized_pnl=_dec(row.unrealized_pnl),
                unrealized_pnl_pct=_dec(row.unrealized_pnl_pct),
            )
            for row in rows
        }

    def finals_without_shadow(self) -> list[tuple[int, str, str]]:
        """Resmi sonucu olup shadow paper_positions satırı olmayan sinyaller.

        Bunlara "takip bitti" iddia edilemez; runner yalnız görünür kılar.
        """
        rows = self.session.execute(
            text(
                """
                SELECT r.signal_id, a.symbol, a.asset_type::text AS asset_type
                FROM signal_results r
                JOIN signals s ON s.id = r.signal_id
                JOIN assets a ON a.id = s.asset_id
                WHERE r.is_final
                  AND NOT EXISTS (
                      SELECT 1 FROM paper_positions p
                      WHERE p.book = 'shadow' AND p.signal_id = r.signal_id
                  )
                ORDER BY r.signal_id
                """
            )
        ).all()
        return [(int(row.signal_id), row.symbol, row.asset_type) for row in rows]

    def claim_closed_notices(self, stamp: datetime) -> list:
        """Resmi sonucu olan ve henüz bildirilmemiş gölge satırlarını iddia eder.

        closed_notified_at IS NULL koşulu tek UPDATE içinde: aynı satır ikinci
        kez dönmez. Mesaj yalnız dönen satırlardan kurulur.
        """
        from src.notify.tracking import ClosedRow

        rows = self.session.execute(
            text(
                """
                UPDATE paper_positions AS p
                SET closed_notified_at = :stamp
                FROM signal_results r, signals s, assets a
                WHERE r.signal_id = p.signal_id
                  AND r.is_final
                  AND p.book = 'shadow'
                  AND p.closed_notified_at IS NULL
                  AND s.id = p.signal_id
                  AND a.id = s.asset_id
                RETURNING
                    p.id AS position_id, p.signal_id, s.asset_id, a.symbol,
                    a.asset_type::text AS asset_type,
                    (SELECT d.status FROM signal_decisions d WHERE d.signal_id = p.signal_id)
                        AS decision_status,
                    r.entry_date, r.exit_date, r.exit_reason,
                    r.net_return_pct, r.net_pnl_try
                """
            ),
            {"stamp": stamp},
        ).all()
        return sorted(
            (
                ClosedRow(
                    position_id=int(row.position_id),
                    signal_id=int(row.signal_id),
                    symbol=row.symbol,
                    asset_type=row.asset_type,
                    decision_status=row.decision_status,
                    entry_date=row.entry_date,
                    exit_date=row.exit_date,
                    exit_reason=row.exit_reason,
                    net_return_pct=Decimal(row.net_return_pct),
                    net_pnl_try=Decimal(row.net_pnl_try),
                    asset_id=int(row.asset_id),
                )
                for row in rows
            ),
            key=lambda item: item.signal_id,
        )

    def release_closed_notices(self, position_ids: list[int], stamp: datetime) -> int:
        """Gönderilemeyen "takip bitti" iddiasını geri alır; yalnız aynı damgayı."""
        if not position_ids:
            return 0
        result = self.session.execute(
            text(
                """
                UPDATE paper_positions
                SET closed_notified_at = NULL
                WHERE id = ANY(CAST(:ids AS bigint[]))
                  AND closed_notified_at = :stamp
                """
            ),
            {"ids": [int(item) for item in position_ids], "stamp": stamp},
        )
        return int(result.rowcount or 0)

    def stop_candidates(self, asset_types: list[str], since: date) -> list:
        """Stop uyarısı adayları: gerçek pozisyonlar (v_positions), gerçek ölçek.

        Dönem = varlığın lotu en son sıfıra indikten sonraki işlemler. Bağlı
        stoplar o dönemin signal_id'li alımlarından; ölçek sinyalin gölge
        satırından. Mumlar dönem başı ve since'ten (geriye bakış) itibaren.
        """
        from src.notify.stop_alert import AlertCandle, LastAlert, LinkedStop, StopCandidate

        positions = self.session.execute(
            text(
                """
                WITH flat AS (
                    SELECT asset_id, MAX(rn) AS rn
                    FROM v_trade_ledger
                    WHERE qty_after = 0
                    GROUP BY asset_id
                ),
                episode AS (
                    SELECT DISTINCT ON (l.asset_id)
                        l.asset_id, l.id AS episode_tx_id, l.tx_date AS episode_start
                    FROM v_trade_ledger l
                    LEFT JOIN flat f ON f.asset_id = l.asset_id
                    WHERE l.rn > COALESCE(f.rn, 0)
                    ORDER BY l.asset_id, l.rn
                )
                SELECT p.asset_id, p.symbol, p.asset_type, p.quantity, p.avg_cost,
                       p.last_close, p.last_close_date, p.unrealized_pnl, p.unrealized_pnl_pct,
                       e.episode_tx_id, e.episode_start
                FROM v_positions p
                JOIN episode e ON e.asset_id = p.asset_id
                WHERE p.asset_type = ANY(CAST(:types AS text[]))
                ORDER BY p.asset_id
                """
            ),
            {"types": list(asset_types)},
        ).all()
        if not positions:
            return []
        ids = [int(row.asset_id) for row in positions]
        stops = self.session.execute(
            text(
                """
                WITH flat AS (
                    SELECT asset_id, MAX(rn) AS rn
                    FROM v_trade_ledger
                    WHERE qty_after = 0
                    GROUP BY asset_id
                )
                SELECT DISTINCT l.asset_id, s.id AS signal_id, s.suggested_stop_price,
                       pp.scale_factor
                FROM v_trade_ledger l
                LEFT JOIN flat f ON f.asset_id = l.asset_id
                JOIN transactions t ON t.id = l.id
                JOIN signals s ON s.id = t.signal_id
                LEFT JOIN paper_positions pp ON pp.signal_id = s.id AND pp.book = 'shadow'
                WHERE l.asset_id = ANY(CAST(:ids AS bigint[]))
                  AND l.rn > COALESCE(f.rn, 0)
                  AND l.tx_type = 'buy'
                """
            ),
            {"ids": ids},
        ).all()
        candles = self.session.execute(
            text(
                """
                SELECT asset_id, date, open, low
                FROM price_history
                WHERE asset_id = ANY(CAST(:ids AS bigint[])) AND date >= :since
                ORDER BY asset_id, date
                """
            ),
            {"ids": ids, "since": since},
        ).all()
        alerts = self.session.execute(
            text(
                """
                SELECT DISTINCT ON (asset_id, episode_tx_id, kind)
                    id, asset_id, episode_tx_id, kind, alert_date, candle_date, low, snoozed_on
                FROM stop_alerts
                WHERE asset_id = ANY(CAST(:ids AS bigint[]))
                ORDER BY asset_id, episode_tx_id, kind, id DESC
                """
            ),
            {"ids": ids},
        ).all()
        found = []
        for row in positions:
            asset_id = int(row.asset_id)
            episode = int(row.episode_tx_id)
            last = None
            noticed = False
            for alert in alerts:
                if int(alert.asset_id) != asset_id or int(alert.episode_tx_id) != episode:
                    continue
                if alert.kind == "no_stop":
                    noticed = True
                else:
                    last = LastAlert(
                        alert_id=int(alert.id),
                        alert_date=alert.alert_date,
                        candle_date=alert.candle_date,
                        low=Decimal(alert.low),
                        snoozed_on=alert.snoozed_on,
                    )
            found.append(
                StopCandidate(
                    asset_id=asset_id,
                    symbol=row.symbol,
                    asset_type=row.asset_type,
                    quantity=Decimal(row.quantity),
                    avg_cost=Decimal(row.avg_cost),
                    last_close=_dec(row.last_close),
                    last_close_date=row.last_close_date,
                    unrealized_pnl=_dec(row.unrealized_pnl),
                    unrealized_pnl_pct=_dec(row.unrealized_pnl_pct),
                    episode_tx_id=episode,
                    episode_start=row.episode_start,
                    stops=tuple(
                        LinkedStop(
                            signal_id=int(item.signal_id),
                            suggested_stop=Decimal(item.suggested_stop_price),
                            scale_factor=_dec(item.scale_factor),
                        )
                        for item in stops
                        if int(item.asset_id) == asset_id
                    ),
                    candles=tuple(
                        AlertCandle(day=item.date, open=Decimal(item.open), low=Decimal(item.low))
                        for item in candles
                        if int(item.asset_id) == asset_id
                    ),
                    last_alert=last,
                    no_stop_noticed=noticed,
                )
            )
        return found

    def claim_stop_alert(self, candidate, decision, today: date) -> int | None:
        """Uyarıyı gönderimden önce yazar (claim). Aynı gün/mum varsa None: gönderme."""
        stop = decision.stop
        row = self.session.execute(
            text(
                """
                INSERT INTO stop_alerts (
                    asset_id, episode_tx_id, kind, signal_id, alert_date, candle_date,
                    stop_price, suggested_stop, scale_factor, low, open, quantity
                )
                VALUES (
                    :asset_id, :episode, 'stop', :signal_id, :today, :candle_date,
                    :stop_price, :suggested_stop, :scale_factor, :low, :open, :quantity
                )
                ON CONFLICT DO NOTHING
                RETURNING id
                """
            ),
            {
                "asset_id": candidate.asset_id,
                "episode": candidate.episode_tx_id,
                "signal_id": stop.signal_id,
                "today": today,
                "candle_date": decision.candle.day,
                "stop_price": stop.real_stop,
                "suggested_stop": stop.suggested_stop,
                "scale_factor": stop.scale_factor,
                "low": decision.candle.low,
                "open": decision.candle.open,
                "quantity": candidate.quantity,
            },
        ).first()
        return None if row is None else int(row.id)

    def claim_no_stop_notice(self, candidate, today: date) -> int | None:
        row = self.session.execute(
            text(
                """
                INSERT INTO stop_alerts (asset_id, episode_tx_id, kind, alert_date, quantity)
                VALUES (:asset_id, :episode, 'no_stop', :today, :quantity)
                ON CONFLICT DO NOTHING
                RETURNING id
                """
            ),
            {
                "asset_id": candidate.asset_id,
                "episode": candidate.episode_tx_id,
                "today": today,
                "quantity": candidate.quantity,
            },
        ).first()
        return None if row is None else int(row.id)

    def release_stop_alerts(self, alert_ids: list[int]) -> int:
        """Gönderilemeyen uyarıların iddiasını siler (susturulmuş olanlara dokunmaz)."""
        if not alert_ids:
            return 0
        result = self.session.execute(
            text(
                """
                DELETE FROM stop_alerts
                WHERE id = ANY(CAST(:ids AS bigint[])) AND snoozed_on IS NULL
                """
            ),
            {"ids": [int(item) for item in alert_ids]},
        )
        return int(result.rowcount or 0)

    def weekly_report_data(self, week_start: date, week_end: date):
        """Haftalık karne verisi. Yalnız okur; hesap saklı alanlardadır."""
        from src.notify.report import FinalRow, RandomRow, WeeklyData

        decisions = self.session.execute(
            text(
                """
                SELECT decision_status FROM v_signal_tracking
                WHERE signal_date BETWEEN :start AND :end
                ORDER BY signal_id
                """
            ),
            {"start": week_start, "end": week_end},
        ).scalars().all()
        finals = self.session.execute(
            text(
                """
                SELECT t.signal_id, t.symbol, t.asset_type, t.decision_status, t.signal_date,
                       r.exit_date, r.exit_reason, r.net_return_pct, r.benchmark_return_pct,
                       r.deposit_return_pct, r.is_success
                FROM signal_results r
                JOIN v_signal_tracking t ON t.signal_id = r.signal_id
                WHERE r.is_final
                ORDER BY r.signal_id
                """
            )
        ).all()
        open_count = self.session.execute(
            text(
                """
                SELECT COUNT(*) FROM v_signal_tracking
                WHERE shadow_status IS NULL OR shadow_status IN ('waiting_entry', 'open')
                """
            )
        ).scalar_one()
        randoms = self.session.execute(
            text(
                """
                SELECT a.asset_type::text AS asset_type, p.signal_date, p.net_return_pct
                FROM paper_positions p
                JOIN assets a ON a.id = p.asset_id
                WHERE p.book = 'random' AND p.status = 'closed'
                ORDER BY p.id
                """
            )
        ).all()
        realized = self.session.execute(
            text("SELECT COUNT(*) AS n, SUM(realized_pnl) AS total FROM v_realized_pnl")
        ).one()
        return WeeklyData(
            week_decisions=list(decisions),
            finals=[
                FinalRow(
                    signal_id=int(row.signal_id),
                    symbol=row.symbol,
                    asset_type=row.asset_type,
                    decision_status=row.decision_status,
                    signal_date=row.signal_date,
                    exit_date=row.exit_date,
                    exit_reason=row.exit_reason,
                    net_return_pct=Decimal(row.net_return_pct),
                    benchmark_return_pct=_dec(row.benchmark_return_pct),
                    deposit_return_pct=_dec(row.deposit_return_pct),
                    is_success=bool(row.is_success),
                )
                for row in finals
            ],
            open_count=int(open_count),
            random_closed=[
                RandomRow(
                    asset_type=row.asset_type,
                    signal_date=row.signal_date,
                    net_return_pct=_dec(row.net_return_pct),
                )
                for row in randoms
            ],
            realized_count=int(realized.n),
            realized_pnl=_dec(realized.total),
        )

    def list_results(self) -> dict:
        """(signal_id, ufuk) -> StoredResult."""
        from src.evaluation.measure import StoredResult

        stmt = select(SignalResult)
        return {
            (int(row.signal_id), int(row.horizon_days)): StoredResult(
                fee_rate=Decimal(row.fee_rate),
                calc_version=int(row.calc_version),
                is_final=bool(row.is_final),
                exit_reason=row.exit_reason,
                exit_date=row.exit_date,
                net_return_pct=Decimal(row.net_return_pct),
                entry_date=row.entry_date,
                deposit_return_pct=_dec(row.deposit_return_pct),
            )
            for row in self.session.scalars(stmt).all()
        }

    def save_result(self, signal_id: int, result, computed_at: datetime) -> None:
        table = SignalResult.__table__
        values = {
            "signal_id": signal_id,
            "horizon_days": result.horizon_days,
            "is_final": result.is_final,
            "entry_date": result.entry_date,
            "entry_price": result.entry_price,
            "exit_date": result.exit_date,
            "exit_price": result.exit_price,
            "exit_reason": result.exit_reason,
            "gross_return_pct": result.gross_return_pct,
            "net_return_pct": result.net_return_pct,
            "net_pnl_try": result.net_pnl_try,
            "max_gain_pct": result.max_gain_pct,
            "max_drawdown_pct": result.max_drawdown_pct,
            "benchmark_return_pct": result.benchmark_return_pct,
            "deposit_return_pct": result.deposit_return_pct,
            "is_success": result.is_success,
            "fee_rate": result.fee_rate,
            "calc_version": result.calc_version,
            "computed_at": computed_at,
        }
        stmt = pg_insert(table).values(**values)
        updates = {key: stmt.excluded[key] for key in values if key not in {"signal_id", "horizon_days"}}
        # Dönem kuralı: yeni mevduat NULL iken eski değer yalnız giriş ve çıkış
        # tarihi aynıysa korunur; dönem değiştiyse eski değer başka döneme aittir.
        updates["deposit_return_pct"] = case(
            (
                and_(
                    stmt.excluded.deposit_return_pct.is_(None),
                    table.c.entry_date == stmt.excluded.entry_date,
                    table.c.exit_date == stmt.excluded.exit_date,
                ),
                table.c.deposit_return_pct,
            ),
            else_=stmt.excluded.deposit_return_pct,
        )
        stmt = stmt.on_conflict_do_update(index_elements=["signal_id", "horizon_days"], set_=updates)
        self.session.execute(stmt)

    def fill_deposit(self, signal_id: int, horizon_days: int, value: Decimal) -> int:
        """Yalnız mevduatı NULL olan satırı doldurur; başka kolona dokunmaz."""
        result = self.session.execute(
            text(
                """
                UPDATE signal_results
                SET deposit_return_pct = :value
                WHERE signal_id = :signal_id
                  AND horizon_days = :horizon
                  AND deposit_return_pct IS NULL
                """
            ),
            {"value": value, "signal_id": signal_id, "horizon": horizon_days},
        )
        return int(result.rowcount or 0)

    def list_signals(self) -> list[Signal]:
        stmt = (
            select(Signal)
            .options(selectinload(Signal.asset), selectinload(Signal.outcomes))
            .order_by(Signal.signal_date, Signal.id)
        )
        return list(self.session.scalars(stmt).unique().all())

    def outcome_exists(self, signal_id: int, horizon_days: int) -> bool:
        stmt = (
            select(SignalOutcome.id)
            .where(
                SignalOutcome.signal_id == signal_id,
                SignalOutcome.horizon_days == horizon_days,
            )
            .limit(1)
        )
        return self.session.scalar(stmt) is not None

    def add_outcome(
        self,
        *,
        signal_id: int,
        horizon_days: int,
        evaluated_at: datetime,
        price_at_horizon: Decimal,
        return_pct: Decimal,
        max_gain_pct: Decimal,
        max_drawdown_pct: Decimal,
        benchmark_return_pct: Decimal | None,
        is_success: bool,
    ) -> bool:
        table = SignalOutcome.__table__
        stmt = (
            pg_insert(table)
            .values(
                signal_id=signal_id,
                horizon_days=horizon_days,
                evaluated_at=evaluated_at,
                price_at_horizon=price_at_horizon,
                return_pct=return_pct,
                max_gain_pct=max_gain_pct,
                max_drawdown_pct=max_drawdown_pct,
                benchmark_return_pct=benchmark_return_pct,
                is_success=is_success,
            )
            .on_conflict_do_nothing(index_elements=["signal_id", "horizon_days"])
            .returning(table.c.id)
        )
        return self.session.execute(stmt).scalar_one_or_none() is not None

    def add_quality_issue(
        self,
        *,
        asset_id: int,
        issue_date: date,
        issue_type: str,
        details: dict,
        excluded_until: date | None,
    ) -> None:
        table = DataQualityIssue.__table__
        stmt = (
            pg_insert(table)
            .values(
                asset_id=asset_id,
                issue_date=issue_date,
                issue_type=issue_type,
                details=details,
                excluded_until=excluded_until,
                created_at=utcnow(),
            )
            .on_conflict_do_nothing(index_elements=["asset_id", "issue_date", "issue_type"])
        )
        self.session.execute(stmt)

    def is_signal_blocked(self, asset_id: int, today: date) -> bool:
        stmt = (
            select(DataQualityIssue.id)
            .where(
                DataQualityIssue.asset_id == asset_id,
                DataQualityIssue.excluded_until.is_not(None),
                DataQualityIssue.excluded_until >= today,
            )
            .limit(1)
        )
        return self.session.scalar(stmt) is not None

    def exclusion_until(self, asset_id: int, today: date) -> date | None:
        stmt = (
            select(DataQualityIssue.excluded_until)
            .where(
                DataQualityIssue.asset_id == asset_id,
                DataQualityIssue.excluded_until.is_not(None),
                DataQualityIssue.excluded_until >= today,
            )
            .order_by(DataQualityIssue.excluded_until.desc())
            .limit(1)
        )
        return self.session.scalar(stmt)

    def start_run(self, run_type: str) -> RunLog:
        run = RunLog(
            run_type=run_type,
            started_at=utcnow(),
            finished_at=None,
            status="running",
            assets_scanned=0,
            signals_created=0,
            errors=[],
        )
        self.session.add(run)
        self.session.flush()
        return run

    def finish_run(
        self,
        run: RunLog,
        *,
        status: str,
        assets_scanned: int,
        signals_created: int,
        errors: list[dict],
        notes: list[str] | None = None,
    ) -> None:
        run.finished_at = utcnow()
        if notes:
            run.notes = list(notes)
        run.status = status
        run.assets_scanned = assets_scanned
        run.signals_created = signals_created
        run.errors = errors

    def alembic_revision(self) -> str | None:
        rows = self.session.execute(text("SELECT version_num FROM alembic_version")).scalars().all()
        if len(rows) != 1:
            return None
        return str(rows[0])

    def claim_slot(self, slot: str) -> bool:
        """Slot bu çalışmanınsa True. Bitmiş veya süren bir çalışmaysa False."""
        row = self.session.execute(
            text(
                """
                INSERT INTO run_slots (slot_key, status, dispatched_at, updated_at)
                VALUES (:slot, 'running', now(), now())
                ON CONFLICT (slot_key) DO UPDATE
                SET status = 'running', updated_at = now()
                WHERE run_slots.status IN ('dispatched', 'waiting', 'failed')
                RETURNING slot_key
                """
            ),
            {"slot": slot},
        ).first()
        return row is not None

    def set_slot_status(self, slot: str, status: str) -> None:
        self.session.execute(
            text(
                """
                UPDATE run_slots
                SET status = :status, updated_at = now()
                WHERE slot_key = :slot
                """
            ),
            {"slot": slot, "status": status},
        )
