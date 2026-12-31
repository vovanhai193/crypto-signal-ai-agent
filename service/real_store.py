"""Reads and writes real trades. The API (the trader's taps) and the tracker
(cron, another process) write the same rows, so every update names the
version it was computed from and loses when the row has moved on."""

from __future__ import annotations

from sqlalchemy import delete, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from service.models import SignalRecord
from service.real_models import ACTIVE_STATUSES, EntryReviewRecord, RealOutboxRecord, RealTradeRecord, TelegramMessageRecord
from service.store import with_utc


class ActiveTradeExists(Exception):
    """The signal already has a PENDING or OPEN real trade."""


def same_levels(trade, review) -> bool:
    """Whether `review` (entry_reviews) judged the trade's present levels."""
    return (trade.stop_loss == review.stop_loss and list(trade.take_profits) == list(review.take_profits)
            and (bool(trade.market_entry) or trade.entry == review.entry))


def thread_of(trade, signals) -> int | None:
    """The message every message about the trade answers: the signal's, or the
    one the trader typed the trade in. `signals`: SignalStore."""
    if trade.signal_id is None:
        return trade.source_message_id
    signal = signals.get(trade.signal_id)
    return signal.telegram_message_id if signal else None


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
        with Session(self._engine) as session:
            record = session.query(RealTradeRecord).filter(
                RealTradeRecord.signal_id == signal_id, RealTradeRecord.status.in_(ACTIVE_STATUSES)).first()
            if record is None:
                return None
            session.expunge(record)
        return with_utc(record)

    def by_source(self, message_id: int) -> RealTradeRecord | None:
        """The trade typed in that message."""
        with Session(self._engine) as session:
            record = session.query(RealTradeRecord).filter_by(source_message_id=message_id).first()
            if record is None:
                return None
            session.expunge(record)
        return with_utc(record)

    def entry_review_for(self, trade) -> EntryReviewRecord | None:
        """The newest review, done or still running, of the trade's levels as
        they are now. An entry left open is judged at whatever the price was."""
        with Session(self._engine) as session:
            rows = (session.query(EntryReviewRecord)
                    .filter(EntryReviewRecord.real_trade_id == trade.id, EntryReviewRecord.status != "FAILED")
                    .order_by(EntryReviewRecord.id.desc()).all())
            session.expunge_all()
        return next((with_utc(r) for r in rows if same_levels(trade, r)), None)

    def entry_verdicts(self) -> dict[int, str]:
        """{entry review id: verdict} of the ones that are done."""
        with Session(self._engine) as session:
            return dict(session.query(EntryReviewRecord.id, EntryReviewRecord.verdict)
                        .filter(EntryReviewRecord.status == "DONE").all())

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
