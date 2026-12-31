"""SignalStore — the only writer/reader of signals.db.

Every method opens a short-lived session; SignalStore itself is cheap to
use from several threads (service/deps.py keeps one per database).
"""

from __future__ import annotations

import re
import sqlite3
import zlib
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Callable

from sqlalchemy import MetaData, create_engine, delete, event, select, update
from sqlalchemy.exc import OperationalError
from sqlalchemy.schema import CreateIndex, CreateTable
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import set_committed_value

from service.management import status_of
from service.models import AgentRunRecord, Base, ScanRunRecord, ShadowSignalRecord, SignalRecord
from service.real_models import RealTradeRecord  # also registers its module's tables for create_all
from shared.schemas import Direction, ShadowSetupPayload, SignalPayload


@dataclass(frozen=True)
class OpenSignalInfo:
    symbol: str
    direction: Direction
    opened_at: datetime
    method: str


def _add_column_if_missing(conn, table: str, column: str, col_type: str) -> None:
    """ALTER TABLE ADD COLUMN, tolerating a concurrent migration that added
    it first: get_store() builds a store per request and the agent sends
    requests in parallel, so several can see the column missing at once."""
    try:
        conn.exec_driver_sql(f"ALTER TABLE {table} ADD COLUMN {column} {col_type}")
    except OperationalError as exc:
        if "duplicate column name" not in str(exc).lower():
            raise


_SCANS_KEPT = timedelta(days=90)
_RUNS_KEPT = timedelta(days=90)  # agent_runs: the agent reads the newest few, the monitor a day


def _schema_fingerprint(dialect) -> int:
    ddl = [str(CreateTable(t).compile(dialect=dialect)) for t in Base.metadata.sorted_tables]
    ddl += sorted(str(CreateIndex(i).compile(dialect=dialect)) for t in Base.metadata.sorted_tables for i in t.indexes)
    return zlib.crc32("\n".join(ddl).encode()) & 0x7FFFFFFF or 1  # 0 = a database never migrated


def _copy_expr(column) -> str:
    """Column value to copy into the rebuilt table. A column that
    _ensure_columns added later is nullable in the old table (ALTER TABLE ADD
    COLUMN cannot add NOT NULL without a default), so old rows may hold NULL
    where the new table says NOT NULL: fill those with the model's default."""
    default = column.default
    if column.nullable or default is None or not default.is_scalar:
        return column.name
    value = default.arg
    literal = str(int(value)) if isinstance(value, bool) else repr(value) if isinstance(value, (int, float)) \
        else "'" + str(value).replace("'", "''") + "'"
    return f"COALESCE({column.name}, {literal})"


def with_utc(record):
    """SQLite drops tzinfo through DateTime(timezone=True): every datetime
    comes back naive though it was stored as aware UTC. Re-attach it, once, at
    every read boundary, so no consumer has to know."""
    for column in record.__table__.columns:
        value = getattr(record, column.name)
        if isinstance(value, datetime) and value.tzinfo is None:
            set_committed_value(record, column.name, value.replace(tzinfo=timezone.utc))
    return record


def _use_wal(dbapi_connection, _record) -> None:
    # Readers and the one writer no longer block each other: the API, two
    # trackers and the Sheet sync share this file.
    try:
        dbapi_connection.execute("PRAGMA journal_mode=WAL")
    except sqlite3.OperationalError:
        pass  # switching needs the file to itself once; a later connection does it


class SignalStore:
    def __init__(self, database_url: str):
        self._engine = create_engine(database_url)
        if self._engine.dialect.name == "sqlite":
            event.listen(self._engine, "connect", _use_wal)
        self._migrate()

    @property
    def engine(self):
        """Shared with RealTradeStore: same database, tables created here."""
        return self._engine

    def _migrate(self) -> None:
        """Bring the file to the tables of the models, once: `user_version`
        holds a fingerprint of them, so a database already there is only read.
        Any change to a model changes the fingerprint; nothing to bump by hand."""
        if self._engine.dialect.name != "sqlite":
            self._create_tables()
            return
        wanted = _schema_fingerprint(self._engine.dialect)
        with self._engine.connect() as conn:
            if conn.exec_driver_sql("PRAGMA user_version").scalar() == wanted:
                return
        self._create_tables()
        self._ensure_columns()
        self._migrate_candle_key()
        self._migrate_real_signal_id()
        with self._engine.begin() as conn:
            for table in Base.metadata.sorted_tables:  # create_all skips the new indexes of an old table
                for index in table.indexes:
                    conn.execute(CreateIndex(index, if_not_exists=True))
            conn.exec_driver_sql(f"PRAGMA user_version = {wanted}")

    def _create_tables(self) -> None:
        # create_all checks then creates: stores opened at once (one per
        # request) can both find a table missing. The loser retries; each try
        # sees at least one more table, so this ends.
        for _ in range(len(Base.metadata.tables)):
            try:
                Base.metadata.create_all(self._engine)
                return
            except OperationalError as exc:
                if "already exists" not in str(exc).lower():
                    raise
        Base.metadata.create_all(self._engine)

    def _ensure_columns(self) -> None:
        # create_all only creates missing TABLES, never missing COLUMNS on a
        # table that already exists — opening an existing signals.db from
        # before closed_at/outcome_rr were added (a real VPS deploy, or any
        # Docker volume that outlives a redeploy) would otherwise crash every
        # read with "no such column". A poor-man's migration (every table: signals,
        # agent_runs, shadow_signals), proportionate to a SQLite project with
        # no Alembic. Only nullable/defaulted columns can be added this way.
        with self._engine.begin() as conn:
            for table in Base.metadata.sorted_tables:
                existing = {
                    row[1]
                    for row in conn.exec_driver_sql(f"PRAGMA table_info({table.name})").fetchall()
                }
                for column in table.columns:
                    if column.name not in existing:
                        _add_column_if_missing(
                            conn, table.name, column.name, column.type.compile(conn.dialect)
                        )

    def _migrate_candle_key(self) -> None:
        """Older databases key `signals` on (symbol, direction, candle_ts); it
        is now per method (models.py)."""
        self._rebuild(SignalRecord.__table__, lambda ddl: "uq_signal_candle_method" not in ddl)

    def _migrate_real_signal_id(self) -> None:
        """Older databases require a signal behind every real trade."""
        self._rebuild(RealTradeRecord.__table__, lambda ddl: re.search(r"\bsignal_id INTEGER NOT NULL", ddl) is not None)

    def _rebuild(self, table, is_old: Callable[[str], bool]) -> None:
        """SQLite cannot alter a constraint, so the table is rebuilt once:
        create the new table, copy, drop, rename. BEGIN IMMEDIATE takes the
        write lock before re-checking, so stores opened concurrently (one per
        request, plus the tracker and the Sheet sync in other processes) never
        run it twice or see half a table."""
        if self._engine.dialect.name != "sqlite":
            return
        name = table.name
        ddl_sql = f"SELECT sql FROM sqlite_master WHERE type = 'table' AND name = '{name}'"

        def outdated(row) -> bool:
            return row is not None and is_old(row[0] or "")

        with self._engine.connect() as conn:
            if not outdated(conn.exec_driver_sql(ddl_sql).fetchone()):
                return
        new = table.to_metadata(MetaData(), name=f"{name}_new")
        ddl = str(CreateTable(new).compile(self._engine))
        indexes = [str(CreateIndex(index).compile(self._engine)) for index in table.indexes]
        columns = ", ".join(c.name for c in table.columns)
        values = ", ".join(_copy_expr(c) for c in table.columns)
        raw = self._engine.raw_connection()
        try:
            db = raw.driver_connection
            db.isolation_level = None  # explicit BEGIN/COMMIT below
            db.execute("BEGIN IMMEDIATE")
            try:
                if outdated(db.execute(ddl_sql).fetchone()):
                    db.execute(f"DROP TABLE IF EXISTS {name}_new")
                    db.execute(ddl)
                    db.execute(f"INSERT INTO {name}_new ({columns}) SELECT {values} FROM {name}")
                    db.execute(f"DROP TABLE {name}")  # and its indexes
                    db.execute(f"ALTER TABLE {name}_new RENAME TO {name}")
                    for index in indexes:
                        db.execute(index)
                db.execute("COMMIT")
            except Exception:
                db.execute("ROLLBACK")
                raise
        finally:
            raw.close()

    def save(self, payload: SignalPayload, management: dict | None = None) -> SignalRecord:
        record = SignalRecord(
            symbol=payload.symbol,
            direction=payload.direction.value,
            entry=payload.entry,
            stop_loss=payload.stop_loss,
            take_profits=payload.take_profits,
            rr=payload.rr,
            confidence=payload.confidence,
            reasons=payload.reasons,
            method=payload.method,
            htf=payload.htf,
            ltf=payload.ltf,
            candle_ts=payload.candle_ts,
            model=payload.model,
            management=management,
            quality_tier=payload.quality_tier,
            invalidation_level=payload.invalidation_level,
            fib_zone=payload.fib_zone,
            poc_zone=payload.poc_zone,
            zone_type=payload.zone_type,
            setup_score=payload.setup_score,
            pattern=payload.pattern,
            context=payload.context,
        )
        with Session(self._engine) as session:
            session.add(record)
            session.commit()
            session.refresh(record)
            session.expunge(record)
        return record

    _normalize_datetimes = staticmethod(with_utc)

    def list_open(self, symbol: str | None = None) -> list[SignalRecord]:
        with Session(self._engine) as session:
            query = session.query(SignalRecord).filter(SignalRecord.status == "ACTIVE")
            if symbol is not None:
                query = query.filter(SignalRecord.symbol == symbol)
            records = query.all()
            session.expunge_all()
        return [self._normalize_datetimes(record) for record in records]

    def list_created_since(self, since: datetime) -> list[SignalRecord]:
        return self._signals(SignalRecord.created_at >= since)

    def _signals(self, *where) -> list[SignalRecord]:
        with Session(self._engine) as session:
            records = session.query(SignalRecord).filter(*where).all()
            session.expunge_all()
        return [with_utc(record) for record in records]

    def list_open_info(self) -> list[OpenSignalInfo]:
        return [
            OpenSignalInfo(
                symbol=record.symbol,
                direction=Direction(record.direction),
                opened_at=record.created_at,
                method=record.method,
            )
            for record in self.list_open()
        ]

    def find_by_candle(
        self, symbol: str, direction: Direction, candle_ts: int, method: str | None = None
    ) -> SignalRecord | None:
        with Session(self._engine) as session:
            record = (
                session.query(SignalRecord)
                .filter(
                    SignalRecord.symbol == symbol,
                    SignalRecord.direction == direction.value,
                    SignalRecord.candle_ts == candle_ts,
                    *([SignalRecord.method == method] if method is not None else []),
                )
                .first()
            )
            if record is not None:
                session.expunge(record)
        return self._normalize_datetimes(record) if record is not None else None

    def count_active(self) -> int:
        with Session(self._engine) as session:
            return session.query(SignalRecord).filter(SignalRecord.status == "ACTIVE").count()

    def relabel_closed(self, min_win_r: float) -> int:
        """Win or breakeven, for every trade already closed in profit, by the
        current `min_win_r`. Only `status` changes, and it follows from
        outcome_rr alone, so another threshold brings the old labels back.
        Until 2026-12-26 a trade closed by time had the status EXPIRED: it gets
        its result here, and the reason moves to close_reason."""
        changed = 0
        with Session(self._engine) as session:
            for model in (SignalRecord, ShadowSignalRecord):
                rows = session.scalars(select(model).where(
                    model.status.in_(("CLOSED_WIN", "CLOSED_BE", "EXPIRED")), model.outcome_rr.is_not(None)))
                for record in rows:
                    status = status_of(record.outcome_rr, min_win_r=min_win_r)
                    timed_out = record.status == "EXPIRED"
                    if timed_out:
                        record.close_reason = "EXPIRED"
                    if (timed_out or status != "CLOSED_LOSS") and status != record.status:
                        record.status = status
                        changed += 1
            session.commit()
        return changed

    def close_signal(
        self, signal_id: int, status: str, outcome_rr: float, closed_at: datetime,
        close_reason: str | None = None,
    ) -> SignalRecord:
        with Session(self._engine) as session:
            record = session.get(SignalRecord, signal_id)
            record.status = status
            record.outcome_rr = outcome_rr
            record.closed_at = closed_at
            record.close_reason = close_reason
            session.commit()
            session.refresh(record)
            session.expunge(record)
            return record

    def set_excursions(
        self, record_id: int, mfe_r: float, mae_r: float, shadow: bool = False,
        last_price: float | None = None, price_at: datetime | None = None,
        tp1_hit_at: datetime | None = None, be_hit_at: datetime | None = None,
        partials_hit: int | None = None,
    ):
        """Per-run tracker progress on an open record; returns it updated.
        tp1_hit_at / be_hit_at are only ever set once (first time seen)."""
        model = ShadowSignalRecord if shadow else SignalRecord
        with Session(self._engine) as session:
            record = session.get(model, record_id)
            record.mfe_r = mfe_r
            record.mae_r = mae_r
            if last_price is not None:
                record.last_price = last_price
                record.price_at = price_at
            if tp1_hit_at is not None and record.tp1_hit_at is None:
                record.tp1_hit_at = tp1_hit_at
            if be_hit_at is not None and record.be_hit_at is None:
                record.be_hit_at = be_hit_at
            if partials_hit is not None:
                record.partials_hit = max(partials_hit, record.partials_hit or 0)
            session.commit()
            session.refresh(record)
            session.expunge(record)
            return record

    def list_missing_costs(self, since: datetime | None) -> list[SignalRecord]:
        """Closed signals with no net_r yet, closed at or after `since`."""
        with Session(self._engine) as session:
            query = session.query(SignalRecord).filter(
                SignalRecord.status != "ACTIVE", SignalRecord.closed_at.is_not(None),
                SignalRecord.outcome_rr.is_not(None), SignalRecord.net_r.is_(None))
            if since is not None:
                query = query.filter(SignalRecord.closed_at >= since)
            records = query.order_by(SignalRecord.id).all()
            session.expunge_all()
        return [self._normalize_datetimes(record) for record in records]

    def set_costs(self, signal_id: int, fee_r: float, funding_r: float, net_r: float) -> None:
        with Session(self._engine) as session:
            session.execute(update(SignalRecord).where(SignalRecord.id == signal_id)
                            .values(fee_r=fee_r, funding_r=funding_r, net_r=net_r))
            session.commit()

    def mark_notified(self, signal_id: int, notified: bool, message_id: int | None = None) -> None:
        with Session(self._engine) as session:
            record = session.get(SignalRecord, signal_id)
            record.telegram_notified = notified
            record.telegram_message_id = message_id
            session.commit()

    def set_review(self, signal_id: int, review: dict, verdict: str) -> str:
        """Store a signal's review once. Returns "stored", "missing" (no such
        signal) or "exists" (already reviewed). One conditional UPDATE, so two
        concurrent posts cannot both store (and both notify)."""
        with Session(self._engine) as session:
            if session.get(SignalRecord, signal_id) is None:
                return "missing"
            result = session.execute(
                update(SignalRecord)
                .where(SignalRecord.id == signal_id, SignalRecord.review_verdict.is_(None))
                .values(review=review, review_verdict=verdict)
            )
            session.commit()
            return "stored" if result.rowcount == 1 else "exists"

    def get(self, signal_id: int) -> SignalRecord | None:
        with Session(self._engine) as session:
            record = session.get(SignalRecord, signal_id)
            if record is None:
                return None
            session.expunge(record)
        return self._normalize_datetimes(record)

    def record_agent_run(
        self,
        symbol: str,
        method: str,
        outcome: str,
        signal_id: int | None = None,
        errors: list | None = None,
        summary: str | None = None,
        model: str | None = None,
    ) -> AgentRunRecord:
        record = AgentRunRecord(
            symbol=symbol, method=method, outcome=outcome,
            signal_id=signal_id, errors=errors, summary=summary, model=model,
        )
        with Session(self._engine) as session:
            session.add(record)
            session.execute(delete(AgentRunRecord).where(AgentRunRecord.ran_at < datetime.now(timezone.utc) - _RUNS_KEPT))
            session.commit()
            session.refresh(record)
            session.expunge(record)
        return record

    def record_scan(self, method: str, found: int, coins: list[dict]) -> int:
        with Session(self._engine) as session:
            record = ScanRunRecord(method=method, found=found, coins=coins)
            session.add(record)
            session.query(ScanRunRecord).filter(ScanRunRecord.ran_at < datetime.now(timezone.utc) - _SCANS_KEPT).delete()
            session.commit()
            return record.id

    def latest_scan(self, method: str) -> ScanRunRecord | None:
        with Session(self._engine) as session:
            record = session.query(ScanRunRecord).filter(ScanRunRecord.method == method).order_by(
                ScanRunRecord.id.desc()).first()
            session.expunge_all()
        if record is not None and record.ran_at.tzinfo is None:  # SQLite drops the zone
            record.ran_at = record.ran_at.replace(tzinfo=timezone.utc)
        return record

    def outcome_of(self, method: str, symbol: str, direction: str, candle_ts: int):
        """(signal, shadow) made from exactly this candle, each or None; with
        neither, the signal the method still has open on this coin and side."""
        with Session(self._engine) as session:
            found = [session.query(table).filter(
                table.method == method, table.symbol == symbol, table.direction == direction,
                table.candle_ts == candle_ts).order_by(table.id.desc()).first()
                for table in (SignalRecord, ShadowSignalRecord)]
            if found == [None, None]:
                found[0] = session.query(SignalRecord).filter_by(
                    method=method, symbol=symbol, direction=direction, status="ACTIVE").first()
            session.expunge_all()
        return tuple(found)

    def list_agent_runs(
        self, symbol: str | None = None, method: str | None = None, limit: int = 20
    ) -> list[AgentRunRecord]:
        with Session(self._engine) as session:
            query = session.query(AgentRunRecord)
            if symbol is not None:
                query = query.filter(AgentRunRecord.symbol == symbol)
            if method is not None:
                query = query.filter(AgentRunRecord.method == method)
            # Most recent first — id as a tiebreak for rows inserted within
            # the same wall-clock second (SQLite's DateTime resolution).
            query = query.order_by(AgentRunRecord.ran_at.desc(), AgentRunRecord.id.desc())
            records = query.limit(limit).all()
            session.expunge_all()
        return records

    def list_all(self, status: str | None = None) -> list[SignalRecord]:
        with Session(self._engine) as session:
            query = session.query(SignalRecord)
            if status is not None:
                query = query.filter(SignalRecord.status == status)
            records = query.all()
            session.expunge_all()
        return [self._normalize_datetimes(record) for record in records]

    # --- shadow setups (own table; see ShadowSignalRecord) ------------------

    def save_shadow(
        self, payload: ShadowSetupPayload, rr: float, errors: list | None = None,
        management: dict | None = None,
    ) -> ShadowSignalRecord:
        record = ShadowSignalRecord(
            symbol=payload.symbol,
            direction=payload.direction.value,
            entry=payload.entry,
            stop_loss=payload.stop_loss,
            take_profits=payload.take_profits,
            rr=rr,
            confidence=payload.confidence,
            reasons=payload.reasons,
            method=payload.method,
            htf=payload.htf,
            ltf=payload.ltf,
            candle_ts=payload.candle_ts,
            skip_reason=payload.skip_reason.value,
            errors=errors,
            model=payload.model,
            management=management,
            quality_tier=payload.quality_tier,
            invalidation_level=payload.invalidation_level,
            fib_zone=payload.fib_zone,
            poc_zone=payload.poc_zone,
            zone_type=payload.zone_type,
            setup_score=payload.setup_score,
            pattern=payload.pattern,
            context=payload.context,
        )
        with Session(self._engine) as session:
            session.add(record)
            session.commit()
            session.refresh(record)
            session.expunge(record)
        return self._normalize_datetimes(record)

    def _query_shadows(self, status: str | None) -> list[ShadowSignalRecord]:
        with Session(self._engine) as session:
            query = session.query(ShadowSignalRecord)
            if status is not None:
                query = query.filter(ShadowSignalRecord.status == status)
            records = query.all()
            session.expunge_all()
        return [self._normalize_datetimes(record) for record in records]

    def get_shadow(self, shadow_id: int) -> ShadowSignalRecord | None:
        with Session(self._engine) as session:
            record = session.get(ShadowSignalRecord, shadow_id)
            if record is None:
                return None
            session.expunge(record)
        return self._normalize_datetimes(record)

    def list_open_shadows(self) -> list[ShadowSignalRecord]:
        return self._query_shadows("ACTIVE")

    def list_all_shadows(self) -> list[ShadowSignalRecord]:
        return self._query_shadows(None)

    def has_active_shadow(self, symbol: str, direction: Direction, method: str | None = None) -> bool:
        """One ACTIVE shadow per (symbol, direction) — per method when `method`
        is given, so two methods' shadows don't block each other."""
        S = ShadowSignalRecord
        query = select(S.id).where(S.status == "ACTIVE", S.symbol == symbol, S.direction == direction.value,
                                   *([S.method == method] if method is not None else [])).limit(1)
        with Session(self._engine) as session:
            return session.scalar(query) is not None

    def close_shadow(
        self, shadow_id: int, status: str, outcome_rr: float, closed_at: datetime,
        close_reason: str | None = None,
    ) -> None:
        with Session(self._engine) as session:
            record = session.get(ShadowSignalRecord, shadow_id)
            record.status = status
            record.outcome_rr = outcome_rr
            record.closed_at = closed_at
            record.close_reason = close_reason
            session.commit()
