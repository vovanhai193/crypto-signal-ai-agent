"""Reads and writes real trades. The API (the trader's taps) and the tracker
(cron, another process) write the same rows, so every update names the
version it was computed from and loses when the row has moved on."""

from __future__ import annotations

from sqlalchemy import delete, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from service.models import SignalRecord
from service.real_models import ACTIVE_STATUSES, RealOutboxRecord, RealTradeRecord, TelegramMessageRecord
from service.store import with_utc


class ActiveTradeExists(Exception):
    """The signal already has a PENDING or OPEN real trade."""


class RealTradeStore:
    def __init__(self, engine):
        self._engine = engine

    def create(self, **values) -> RealTradeRecord:
        record = RealTradeRecord(**values)
        with Session(self._engine) as session:
            session.add(record)
            try:
                session.commit()
            except IntegrityError as exc:
                if "UNIQUE" not in str(exc):
                    raise
                raise ActiveTradeExists(values.get("signal_id")) from exc
            session.refresh(record)
            session.expunge(record)
        return with_utc(record)

    def get(self, trade_id: int) -> RealTradeRecord | None:
        with Session(self._engine) as session:
            record = session.get(RealTradeRecord, trade_id)
            if record is None:
                return None
            session.expunge(record)
        return with_utc(record)

    def active_for(self, signal_id: int) -> RealTradeRecord | None:
        return next((t for t in self.list(ACTIVE_STATUSES) if t.signal_id == signal_id), None)

    def list(self, statuses: tuple[str, ...] | None = None) -> list[RealTradeRecord]:
        with Session(self._engine) as session:
            query = session.query(RealTradeRecord)
            if statuses is not None:
                query = query.filter(RealTradeRecord.status.in_(statuses))
            records = query.order_by(RealTradeRecord.id).all()
            session.expunge_all()
        return [with_utc(r) for r in records]

    def update(self, trade_id: int, expected_version: int, messages: list[dict] = (), at=None,
               **values) -> RealTradeRecord | None:
        """The updated trade, or None when it is gone or changed since
        `expected_version` was read (nothing is written then). `messages` go
        to the outbox in the same transaction, dated `at`."""
        with Session(self._engine) as session:
            try:
                result = session.execute(
                    update(RealTradeRecord)
                    .where(RealTradeRecord.id == trade_id, RealTradeRecord.version == expected_version)
                    .values(**values, version=expected_version + 1)
                )
                if result.rowcount == 1:
                    session.add_all(RealOutboxRecord(real_trade_id=trade_id, text=m["text"],
                                                     reply_markup=m["reply_markup"], **({"created_at": at} if at else {}))
                                    for m in messages)
                session.commit()
            except IntegrityError as exc:
                if "UNIQUE" not in str(exc):
                    raise
                raise ActiveTradeExists(trade_id) from exc
        return self.get(trade_id) if result.rowcount == 1 else None

    def outbox(self) -> list[RealOutboxRecord]:
        """Messages still to be delivered, oldest first."""
        with Session(self._engine) as session:
            rows = session.query(RealOutboxRecord).order_by(RealOutboxRecord.id).all()
            session.expunge_all()
        return [with_utc(r) for r in rows]

    def drop_from_outbox(self, message_id: int) -> None:
        with Session(self._engine) as session:
            session.execute(delete(RealOutboxRecord).where(RealOutboxRecord.id == message_id))
            session.commit()

    def link_message(self, chat_id: str, message_id: int, signal_id: int | None = None,
                     real_trade_id: int | None = None) -> None:
        with Session(self._engine) as session:
            session.merge(TelegramMessageRecord(chat_id=str(chat_id), message_id=message_id, signal_id=signal_id,
                                                real_trade_id=real_trade_id))
            session.commit()

    def find_message(self, chat_id: str, message_id: int) -> tuple[int | None, int | None]:
        """(signal_id, real_trade_id) a message is about; (None, None) if unknown."""
        with Session(self._engine) as session:
            row = session.get(TelegramMessageRecord, (str(chat_id), message_id))
            if row is not None:
                return row.signal_id, row.real_trade_id
            found = session.query(SignalRecord.id).filter(SignalRecord.telegram_message_id == message_id).first()
        return (found[0] if found else None), None
