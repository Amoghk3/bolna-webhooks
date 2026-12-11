from datetime import datetime
from typing import Any

from sqlalchemy import Index, SmallInteger, Text, func, text
from sqlalchemy.dialects.postgresql import JSONB, TIMESTAMP
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class CallEvent(Base):
    """Append-only log of every distinct webhook event received."""

    __tablename__ = "call_events"

    event_id: Mapped[str] = mapped_column(Text, primary_key=True)
    call_id: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False)
    event_ts: Mapped[datetime] = mapped_column(
        TIMESTAMP(timezone=True), nullable=False
    )
    # "metadata" is reserved on SQLAlchemy models (Base.metadata holds the
    # schema), so the Python attribute is renamed. The DB column is still "metadata".
    event_metadata: Mapped[dict[str, Any]] = mapped_column(
        "metadata", JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    received_at: Mapped[datetime] = mapped_column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (
        Index("ix_call_events_call_id_event_ts", "call_id", "event_ts"),
    )


class Call(Base):
    """Current state of each call, derived from its events."""

    __tablename__ = "calls"

    call_id: Mapped[str] = mapped_column(Text, primary_key=True)
    status: Mapped[str] = mapped_column(Text, nullable=False)
    # Position in the lifecycle: initiated=0 ... completed/failed=3.
    status_rank: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    # Provider timestamp of the event that set the current status.
    status_ts: Mapped[datetime] = mapped_column(
        TIMESTAMP(timezone=True), nullable=False
    )
    # Which event set the current status (useful for debugging).
    last_event_id: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )

    # Supports GET /calls, which lists the most recently updated calls first.
    __table_args__ = (Index("ix_calls_updated_at", "updated_at"),)
