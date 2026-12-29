"""Repository ile aynı yazma ve okuma yüzeyi. Ağ ve veritabanı kullanmaz."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, date, datetime
from decimal import Decimal

from src.config import DEFAULT_RULE_WEIGHTS
from src.data.types import Candle
from src.db.models import Asset, AssetType, Signal, SignalDecision, SignalOutcome
from src.db.repository import asset_type_value
from src.portfolio.guards import assert_sell_fits


class _PaperRow:
    def __init__(self, book: str, signal_id: int, position_id: int, state) -> None:
        self.book = book
        self.signal_id = signal_id
        self.position_id = position_id
        self.state = state
        self.closed_notified_at: datetime | None = None


class _Nested:
    def __enter__(self) -> _Nested:
        return self

    def __exit__(self, *_args: object) -> bool:
        return False


class _Session:
    def begin_nested(self) -> _Nested:
        return _Nested()


class MemoryRepository:
    def __init__(self) -> None:
        self.session = _Session()
        self.assets: list[Asset] = []
        self.prices: dict[int, list[Candle]] = {}
        self.first_seen: dict[tuple[int, date], tuple[Decimal, Decimal]] = {}
        self.paper: list = []
        self.settings: dict[str, str] = {}
        self.rates: list[tuple[str, date, Decimal]] = []
        self.snapshots: list[tuple[int, date, Decimal]] = []
        self._next_paper = 1
        self.signals: list[Signal] = []
        self.decisions: list[SignalDecision] = []
        self.trades: list[dict] = []
        self.outcomes: list[SignalOutcome] = []
        self.weights: dict[str, dict[str, Decimal]] = {}
        self._next_asset = 1
        self._next_signal = 1
        self._next_outcome = 1
        self.results: dict[tuple[int, int], object] = {}
        self.marks: dict[int, object] = {}
        self.issues: list[dict] = []
        # v_positions karşılığı: asset_id -> RealPosition (testler doldurur).
        self.real: dict[int, object] = {}
        # v_realized_pnl karşılığı: (satış sayısı, toplam K/Z).
        self.realized: tuple[int, Decimal | None] = (0, None)
        self.fail_tracking = False
        # Stop uyarısı (d): taban adaylar (last_alert'siz) ve stop_alerts satırları.
        self.stop_positions: list = []
        self.stop_alerts: list[dict] = []
        self.fail_stop = False

    def add_asset(
        self,
        *,
        symbol: str,
        name: str,
        asset_type: AssetType,
        is_active: bool = True,
        is_benchmark: bool = False,
    ) -> Asset:
        asset = Asset(
            id=self._next_asset,
            symbol=symbol,
            name=name,
            asset_type=asset_type,
            is_bist30=False,
            is_bist100=asset_type == AssetType.stock and not is_benchmark,
            is_active=is_active,
            is_benchmark=is_benchmark,
            created_at=datetime.now(UTC),
        )
        self._next_asset += 1
        self.assets.append(asset)
        return asset

    def list_active(self, asset_types: list[str]) -> list[Asset]:
        return [
            asset
            for asset in self.assets
            if asset.is_active and asset_type_value(asset.asset_type) in asset_types
        ]

    def list_benchmarks(self) -> list[Asset]:
        return [asset for asset in self.assets if asset.is_benchmark]

    def upsert_prices(self, asset_id: int, candles: list[Candle]) -> None:
        existing = {candle.date: candle for candle in self.prices.get(asset_id, [])}
        for candle in candles:
            key = (asset_id, candle.date)
            if key not in self.first_seen:
                self.first_seen[key] = (candle.close, candle.volume)
            existing[candle.date] = candle
        self.prices[asset_id] = [existing[day] for day in sorted(existing)]

    def get_prices(self, asset_id: int) -> list[Candle]:
        return list(self.prices.get(asset_id, []))

    def is_signal_blocked(self, asset_id: int, today: date) -> bool:
        return False

    def exclusion_until(self, asset_id: int, today: date) -> date | None:
        return None

    def get_weights(self, asset_type: str) -> dict[str, Decimal]:
        stored = self.weights.get(asset_type)
        if stored is not None:
            return dict(stored)
        return dict(DEFAULT_RULE_WEIGHTS)

    def has_recent_signal(self, asset_id: int, since: date) -> bool:
        return any(
            signal.asset_id == asset_id and signal.signal_date >= since for signal in self.signals
        )

    def add_quality_issue(self, **kwargs: object) -> None:
        key = (kwargs["asset_id"], kwargs["issue_date"], kwargs["issue_type"])
        if all((i["asset_id"], i["issue_date"], i["issue_type"]) != key for i in self.issues):
            self.issues.append(dict(kwargs))

    def create_signal(self, **kwargs: object) -> int | None:
        asset_id = int(kwargs["asset_id"])
        signal_date = kwargs["signal_date"]
        for existing in self.signals:
            if existing.asset_id == asset_id and existing.signal_date == signal_date:
                return None
        signal = Signal(id=self._next_signal, created_at=datetime.now(UTC), **kwargs)
        signal.outcomes = []
        signal.asset = next(asset for asset in self.assets if asset.id == asset_id)
        self._next_signal += 1
        self.signals.append(signal)
        return signal.id

    def open_pending_decision(self, signal_id: int) -> None:
        self.decisions.append(SignalDecision(signal_id=signal_id, status="pending"))

    def ensure_decisions(self) -> list[int]:
        known = {decision.signal_id for decision in self.decisions}
        opened = [signal.id for signal in self.signals if signal.id not in known]
        for signal_id in opened:
            self.decisions.append(SignalDecision(signal_id=signal_id, status="pending"))
        return sorted(opened)

    def set_decision_message(self, signal_id: int, message_id: int) -> None:
        for decision in self.decisions:
            if decision.signal_id == signal_id:
                decision.telegram_message_id = message_id

    def list_pending_decisions(self) -> list[tuple[SignalDecision, Signal]]:
        signals = {signal.id: signal for signal in self.signals}
        return [
            (decision, signals[decision.signal_id])
            for decision in self.decisions
            if decision.status == "pending" and decision.signal_id in signals
        ]

    def expire_decision(self, signal_id: int) -> None:
        for decision in self.decisions:
            if decision.signal_id == signal_id and decision.status == "pending":
                decision.status = "expired"
                decision.decided_at = datetime.now(UTC)

    def list_expired_decisions(self) -> list[tuple[SignalDecision, Signal]]:
        signals = {signal.id: signal for signal in self.signals}
        return [
            (decision, signals[decision.signal_id])
            for decision in self.decisions
            if decision.status == "expired" and decision.signal_id in signals
        ]

    def clear_decision_message(self, signal_id: int) -> None:
        for decision in self.decisions:
            if decision.signal_id == signal_id:
                decision.telegram_message_id = None

    def mark_reminder_sent(self, signal_id: int, when: datetime) -> None:
        for decision in self.decisions:
            if decision.signal_id == signal_id and decision.reminder_sent_at is None:
                decision.reminder_sent_at = when

    def portfolio_inconsistencies(self) -> list[tuple[str, str]]:
        return []

    def position_values(self) -> list:
        return []

    def held_quantity(self, asset_id: int) -> Decimal:
        quantity = Decimal("0")
        for trade in self.trades:
            if trade["asset_id"] != asset_id or trade["is_cancelled"]:
                continue
            if trade["tx_type"] == "buy":
                quantity += trade["quantity"]
            elif trade["tx_type"] == "sell":
                quantity -= trade["quantity"]
        return quantity

    def record_sell(self, *, asset_id: int, quantity: Decimal, **_kwargs: object) -> int:
        assert_sell_fits(self.held_quantity(asset_id), quantity)
        self.trades.append(
            {
                "asset_id": asset_id,
                "tx_type": "sell",
                "quantity": quantity,
                "is_cancelled": False,
            }
        )
        return len(self.trades)

    def list_signals(self) -> list[Signal]:
        return list(self.signals)

    def list_paper(self, book: str) -> list:
        found = []
        for row in self.paper:
            if row.book != book:
                continue
            mark = self.marks.get(row.position_id)
            found.append(
                replace(
                    row.state,
                    position_id=row.position_id,
                    fee_rate=None if mark is None else mark.fee_rate,
                    calc_version=None if mark is None else mark.calc_version,
                )
            )
        return found

    def save_paper_marks(self, position_id: int, mark) -> None:
        self.marks[position_id] = mark

    def set_signal_anchor(self, signal_id: int, anchor: list[dict]) -> None:
        signal = next(item for item in self.signals if item.id == signal_id)
        if not signal.scale_anchor:
            signal.scale_anchor = anchor

    def set_paper_anchor(self, position_id: int, anchor: list[dict]) -> None:
        for row in self.paper:
            if row.position_id == position_id and not row.state.scale_anchor:
                row.state = replace(row.state, scale_anchor=anchor)

    def first_seen_close(self, asset_id: int, day: date) -> Decimal | None:
        found = self.first_seen.get((asset_id, day))
        return None if found is None else found[0]

    def list_scale_issues(self, since: date) -> list[tuple[int, str, str, str, date, dict]]:
        found = []
        for issue in self.issues:
            if issue["issue_date"] < since:
                continue
            if issue["issue_type"] not in {"price_rescale", "price_revision"}:
                continue
            asset = next(item for item in self.assets if item.id == issue["asset_id"])
            found.append(
                (
                    asset.id,
                    asset.symbol,
                    asset_type_value(asset.asset_type),
                    issue["issue_type"],
                    issue["issue_date"],
                    dict(issue["details"]),
                )
            )
        return sorted(found, key=lambda item: (item[4], item[1], item[3]))

    def list_break_issues(self) -> list[tuple[int, str, str, date, dict]]:
        found = []
        for issue in self.issues:
            if issue["issue_type"] != "price_break":
                continue
            asset = next(item for item in self.assets if item.id == issue["asset_id"])
            found.append((
                asset.id, asset.symbol, asset_type_value(asset.asset_type),
                issue["issue_date"], dict(issue["details"]),
            ))
        return sorted(found, key=lambda item: (item[3], item[1]))

    def tracked_asset_ids(self) -> set[int]:
        return {signal.asset_id for signal in self.signals} | {
            row.state.asset_id for row in self.paper
        }

    def list_rates(self, series: str) -> list[tuple[date, Decimal]]:
        return sorted((day, rate) for name, day, rate in self.rates if name == series)

    def _decision_status(self, signal_id: int) -> str | None:
        found = next((item for item in self.decisions if item.signal_id == signal_id), None)
        return None if found is None else found.status

    def _shadow(self, signal_id: int) -> _PaperRow | None:
        return next(
            (row for row in self.paper if row.book == "shadow" and row.signal_id == signal_id),
            None,
        )

    def list_tracking(self, asset_types: list[str], exclude_ids: list[int]) -> list:
        from src.notify.tracking import TrackingRow

        if self.fail_tracking:
            raise RuntimeError("v_signal_tracking okunamadı")
        found = []
        for signal in self.signals:
            asset = next(item for item in self.assets if item.id == signal.asset_id)
            asset_type = asset_type_value(asset.asset_type)
            if asset_type not in asset_types or signal.id in exclude_ids:
                continue
            row = self._shadow(signal.id)
            status = None if row is None else row.state.status
            if status == "closed":
                continue
            mark = None if row is None else self.marks.get(row.position_id)
            mark_price = None if mark is None else mark.mark_price
            distance = None
            if row is not None and status == "open" and mark_price is not None and mark_price > 0:
                distance = (mark_price - row.state.stop_price) / mark_price * 100
            bars = self.prices.get(signal.asset_id, [])
            last = max(bars, key=lambda candle: candle.date) if bars else None
            found.append(
                TrackingRow(
                    signal_id=signal.id,
                    asset_id=signal.asset_id,
                    symbol=asset.symbol,
                    asset_type=asset_type,
                    signal_date=signal.signal_date,
                    signal_price=Decimal(signal.price),
                    suggested_quantity=Decimal(signal.suggested_quantity),
                    stop_price=Decimal(signal.suggested_stop_price),
                    decision_status=self._decision_status(signal.id),
                    shadow_status=status,
                    entry_date=None if row is None else row.state.entry_date,
                    entry_price=None if row is None else row.state.entry_price,
                    mark_date=None if mark is None else mark.mark_date,
                    mark_price=mark_price,
                    net_return_pct=None if mark is None else mark.net_return_pct,
                    net_pnl_try=None if mark is None else mark.net_pnl_try,
                    stop_distance_pct=distance,
                    scale_factor=None if mark is None else mark.scale_factor,
                    last_raw_close=None if last is None else last.close,
                    last_raw_close_date=None if last is None else last.date,
                )
            )
        return sorted(found, key=lambda item: (item.signal_date, item.signal_id), reverse=True)

    def real_positions(self, asset_ids: list[int]) -> dict:
        return {asset_id: self.real[asset_id] for asset_id in asset_ids if asset_id in self.real}

    def stop_candidates(self, asset_types: list[str], since: date) -> list:
        from dataclasses import replace as dc_replace

        from src.notify.stop_alert import LastAlert

        if self.fail_stop:
            raise RuntimeError("stop adayları okunamadı")
        found = []
        for base in self.stop_positions:
            if base.asset_type not in asset_types:
                continue
            rows = [
                row for row in self.stop_alerts
                if row["asset_id"] == base.asset_id and row["episode_tx_id"] == base.episode_tx_id
            ]
            stops = [row for row in rows if row["kind"] == "stop"]
            last = None
            if stops:
                row = max(stops, key=lambda item: item["id"])
                last = LastAlert(
                    alert_id=row["id"], alert_date=row["alert_date"], candle_date=row["candle_date"],
                    low=row["low"], snoozed_on=row["snoozed_on"],
                )
            found.append(dc_replace(
                base,
                candles=tuple(item for item in base.candles if item.day >= since),
                last_alert=last,
                no_stop_noticed=any(row["kind"] == "no_stop" for row in rows),
            ))
        return found

    def _insert_stop_row(self, row: dict) -> int | None:
        for other in self.stop_alerts:
            if other["asset_id"] != row["asset_id"] or other["kind"] != row["kind"]:
                continue
            if row["kind"] == "stop" and (
                other["alert_date"] == row["alert_date"] or other["candle_date"] == row["candle_date"]
            ):
                return None
            if row["kind"] == "no_stop" and other["episode_tx_id"] == row["episode_tx_id"]:
                return None
        row["id"] = max((item["id"] for item in self.stop_alerts), default=0) + 1
        self.stop_alerts.append(row)
        return row["id"]

    def claim_stop_alert(self, candidate, decision, today: date) -> int | None:
        return self._insert_stop_row({
            "asset_id": candidate.asset_id, "episode_tx_id": candidate.episode_tx_id, "kind": "stop",
            "alert_date": today, "candle_date": decision.candle.day, "low": decision.candle.low,
            "stop_price": decision.stop.real_stop, "snoozed_on": None,
        })

    def claim_no_stop_notice(self, candidate, today: date) -> int | None:
        return self._insert_stop_row({
            "asset_id": candidate.asset_id, "episode_tx_id": candidate.episode_tx_id, "kind": "no_stop",
            "alert_date": today, "candle_date": None, "low": None, "snoozed_on": None,
        })

    def release_stop_alerts(self, alert_ids: list[int]) -> int:
        before = len(self.stop_alerts)
        self.stop_alerts = [
            row for row in self.stop_alerts
            if not (row["id"] in alert_ids and row["snoozed_on"] is None)
        ]
        return before - len(self.stop_alerts)

    def finals_without_shadow(self) -> list[tuple[int, str, str]]:
        found = []
        for (signal_id, _horizon), result in sorted(self.results.items()):
            if not result.is_final or self._shadow(signal_id) is not None:
                continue
            signal = next(item for item in self.signals if item.id == signal_id)
            asset = next(item for item in self.assets if item.id == signal.asset_id)
            found.append((signal_id, asset.symbol, asset_type_value(asset.asset_type)))
        return found

    def claim_closed_notices(self, stamp: datetime) -> list:
        from src.notify.tracking import ClosedRow

        claimed = []
        for (signal_id, _horizon), result in sorted(self.results.items()):
            row = self._shadow(signal_id)
            if not result.is_final or row is None or row.closed_notified_at is not None:
                continue
            row.closed_notified_at = stamp
            signal = next(item for item in self.signals if item.id == signal_id)
            asset = next(item for item in self.assets if item.id == signal.asset_id)
            claimed.append(
                ClosedRow(
                    position_id=row.position_id,
                    signal_id=signal_id,
                    symbol=asset.symbol,
                    asset_type=asset_type_value(asset.asset_type),
                    decision_status=self._decision_status(signal_id),
                    entry_date=result.entry_date,
                    exit_date=result.exit_date,
                    exit_reason=result.exit_reason,
                    net_return_pct=result.net_return_pct,
                    net_pnl_try=result.net_pnl_try,
                    asset_id=signal.asset_id,
                )
            )
        return claimed

    def release_closed_notices(self, position_ids: list[int], stamp: datetime) -> int:
        released = 0
        for row in self.paper:
            if row.position_id in position_ids and row.closed_notified_at == stamp:
                row.closed_notified_at = None
                released += 1
        return released

    def weekly_report_data(self, week_start: date, week_end: date):
        from src.notify.report import FinalRow, RandomRow, WeeklyData

        decisions = [
            self._decision_status(signal.id)
            for signal in sorted(self.signals, key=lambda item: item.id)
            if week_start <= signal.signal_date <= week_end
        ]
        finals = []
        for (signal_id, _horizon), result in sorted(self.results.items()):
            if not result.is_final:
                continue
            signal = next(item for item in self.signals if item.id == signal_id)
            asset = next(item for item in self.assets if item.id == signal.asset_id)
            finals.append(
                FinalRow(
                    signal_id=signal_id,
                    symbol=asset.symbol,
                    asset_type=asset_type_value(asset.asset_type),
                    decision_status=self._decision_status(signal_id),
                    signal_date=signal.signal_date,
                    exit_date=result.exit_date,
                    exit_reason=result.exit_reason,
                    net_return_pct=result.net_return_pct,
                    benchmark_return_pct=result.benchmark_return_pct,
                    deposit_return_pct=result.deposit_return_pct,
                    is_success=result.is_success,
                )
            )
        open_count = 0
        for signal in self.signals:
            row = self._shadow(signal.id)
            if row is None or row.state.status != "closed":
                open_count += 1
        randoms = []
        for row in self.paper:
            if row.book != "random" or row.state.status != "closed":
                continue
            mark = self.marks.get(row.position_id)
            randoms.append(
                RandomRow(
                    asset_type=row.state.asset_type,
                    signal_date=row.state.signal_date,
                    net_return_pct=None if mark is None else mark.net_return_pct,
                )
            )
        count, total = self.realized
        return WeeklyData(
            week_decisions=decisions,
            finals=finals,
            open_count=open_count,
            random_closed=randoms,
            realized_count=count,
            realized_pnl=total,
        )

    def list_results(self) -> dict:
        from src.evaluation.measure import StoredResult

        return {
            key: StoredResult(
                fee_rate=row.fee_rate,
                calc_version=row.calc_version,
                is_final=row.is_final,
                exit_reason=row.exit_reason,
                exit_date=row.exit_date,
                net_return_pct=row.net_return_pct,
                entry_date=row.entry_date,
                deposit_return_pct=row.deposit_return_pct,
            )
            for key, row in self.results.items()
        }

    def save_result(self, signal_id: int, result, computed_at: datetime) -> None:
        del computed_at
        key = (signal_id, result.horizon_days)
        previous = self.results.get(key)
        if (
            previous is not None
            and result.deposit_return_pct is None
            and previous.entry_date == result.entry_date
            and previous.exit_date == result.exit_date
        ):
            result = replace(result, deposit_return_pct=previous.deposit_return_pct)
        self.results[key] = result

    def fill_deposit(self, signal_id: int, horizon_days: int, value: Decimal) -> int:
        row = self.results.get((signal_id, horizon_days))
        if row is None or row.deposit_return_pct is not None:
            return 0
        self.results[(signal_id, horizon_days)] = replace(row, deposit_return_pct=value)
        return 1

    def save_paper(self, state) -> int:
        for row in self.paper:
            same_shadow = state.book == "shadow" and row.signal_id == state.signal_id
            same_random = (
                state.book != "shadow"
                and row.book == state.book
                and row.state.asset_id == state.asset_id
                and row.state.signal_date == state.signal_date
            )
            if row.book == state.book and (same_shadow or same_random):
                anchor = row.state.scale_anchor
                row.state = state if state.scale_anchor or not anchor else replace(state, scale_anchor=anchor)
                return row.position_id
        position_id = self._next_paper
        self._next_paper += 1
        self.paper.append(_PaperRow(state.book, state.signal_id, position_id, state))
        return position_id

    def save_paper_snapshot(self, position_id: int, day: date, close: Decimal) -> None:
        self.snapshots = [
            item for item in self.snapshots if not (item[0] == position_id and item[1] == day)
        ]
        self.snapshots.append((position_id, day, close))

    def get_setting(self, key: str) -> str | None:
        return self.settings.get(key)

    def ensure_setting(self, key: str, value: str) -> str:
        if key not in self.settings:
            self.settings[key] = value
        return self.settings[key]

    def set_setting(self, key: str, value: str) -> None:
        self.settings[key] = value

    def mark_notice_once(self, key: str, day: str) -> bool:
        if self.settings.get(key) == day:
            return False
        self.settings[key] = day
        return True

    def replace_rates(self, series: str, rows: list[tuple[date, Decimal]]) -> None:
        self.rates = [(series, day, rate) for day, rate in rows]

    def get_by_symbol(self, symbol: str) -> Asset | None:
        return next((asset for asset in self.assets if asset.symbol == symbol), None)

    def get_by_ids(self, asset_ids: list[int]) -> list[Asset]:
        wanted = set(asset_ids)
        return [asset for asset in self.assets if asset.id in wanted]

    def add_outcome(self, **kwargs: object) -> bool:
        signal_id = int(kwargs["signal_id"])
        horizon = int(kwargs["horizon_days"])
        for existing in self.outcomes:
            if existing.signal_id == signal_id and existing.horizon_days == horizon:
                return False
        outcome = SignalOutcome(id=self._next_outcome, **kwargs)
        self._next_outcome += 1
        self.outcomes.append(outcome)
        signal = next(item for item in self.signals if item.id == signal_id)
        signal.outcomes.append(outcome)
        return True
