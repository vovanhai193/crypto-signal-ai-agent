"""SignalStore — the only writer/reader of signals.db.

Every method opens a short-lived session; SignalStore itself is cheap to
construct per request (one engine per instance, SQLite-friendly).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from service.models import Base, SignalRecord
from shared.schemas import Direction, SignalPayload


@dataclass(frozen=True)
class OpenSignalInfo:
    symbol: str
    direction: Direction
    opened_at: datetime


class SignalStore:
    def __init__(self, database_url: str):
        self._engine = create_engine(database_url)
        Base.metadata.create_all(self._engine)

    def save(self, payload: SignalPayload) -> SignalRecord:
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
        )
        with Session(self._engine) as session:
            session.add(record)
            session.commit()
            session.refresh(record)
            session.expunge(record)
        return record

    @staticmethod
    def _normalize_created_at(record: SignalRecord) -> SignalRecord:
        # SQLite drops tzinfo through DateTime(timezone=True) — every
        # created_at round-tripped through it comes back naive, even though
        # it was stored as an aware UTC datetime. Re-attach UTC rather than
        # trust tzinfo to have survived. Applied once at every read boundary
        # so no consumer (list_open_info, GET /signals, future callers) can
        # rediscover this the way Task 12's smoke test did.
        if record.created_at.tzinfo is None:
            record.created_at = record.created_at.replace(tzinfo=timezone.utc)
        return record

    def list_open(self, symbol: str | None = None) -> list[SignalRecord]:
        with Session(self._engine) as session:
            query = session.query(SignalRecord).filter(SignalRecord.status == "ACTIVE")
            if symbol is not None:
                query = query.filter(SignalRecord.symbol == symbol)
            records = query.all()
            session.expunge_all()
        return [self._normalize_created_at(record) for record in records]

    def list_open_info(self) -> list[OpenSignalInfo]:
        return [
            OpenSignalInfo(
                symbol=record.symbol,
                direction=Direction(record.direction),
                opened_at=record.created_at,
            )
            for record in self.list_open()
        ]

    def find_by_candle(
        self, symbol: str, direction: Direction, candle_ts: int
    ) -> SignalRecord | None:
        with Session(self._engine) as session:
            record = (
                session.query(SignalRecord)
                .filter(
                    SignalRecord.symbol == symbol,
                    SignalRecord.direction == direction.value,
                    SignalRecord.candle_ts == candle_ts,
                )
                .first()
            )
            if record is not None:
                session.expunge(record)
        return self._normalize_created_at(record) if record is not None else None

    def count_active(self) -> int:
        with Session(self._engine) as session:
            return session.query(SignalRecord).filter(SignalRecord.status == "ACTIVE").count()
