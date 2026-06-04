from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import (
    Boolean,
    DateTime,
    Index,
    Integer,
    String,
    Text,
    event,
)
from sqlalchemy.dialects.postgresql import JSON as PG_JSON
from sqlalchemy.dialects.sqlite import JSON as SQLITE_JSON
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


def _json_column():
    """
    Returns the right JSON column type for the current dialect.
    PostgreSQL gets native JSONB-compatible JSON.
    SQLite gets its own JSON type (used in tests).
    We use a plain JSON type here — switching to JSONB in production
    is a one-line Alembic migration change.
    """
    # SQLAlchemy picks the right dialect at query time,
    # so we use a generic approach: store as Text, load as JSON.
    # For production PostgreSQL use PG_JSON directly.
    return Text()


class RunRecord(Base):
    """
    One row per agent run.
    Created when TraceSession opens, updated when it closes.
    This is the only table that allows updates — and only to
    end_time and status, never to run_id or start_time.
    """
    __tablename__ = "runs"

    run_id:     Mapped[str] = mapped_column(String(36), primary_key=True)
    agent_id:   Mapped[str] = mapped_column(String(255), nullable=False)
    start_time: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )
    end_time:   Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True,
    )
    status:     Mapped[str] = mapped_column(
        String(50), nullable=False, default="running"
    )
    # JSON string storing arbitrary metadata passed to TraceSession
    metadata_json: Mapped[str] = mapped_column(Text(), nullable=False, default="{}")
    record_count:  Mapped[int] = mapped_column(Integer(), nullable=False, default=0)
    public_key_pem: Mapped[str] = mapped_column(Text(), nullable=False, default="")


class ProvenanceRecordRow(Base):
    """
    One row per provenance event.
    This table is append-only — rows are never updated or deleted.
    The immutability is enforced by:
      1. Application layer: Ledger.insert() only ever does INSERT
      2. Database layer:    A trigger blocks UPDATE and DELETE
                           (added in the Alembic migration)
    """
    __tablename__ = "provenance_records"

    # Auto-incrementing surrogate key for efficient range queries
    # The real identity is (run_id, sequence_num)
    id: Mapped[int] = mapped_column(Integer(), primary_key=True, autoincrement=True)

    # From ProvenanceRecord
    record_id:        Mapped[str] = mapped_column(String(36),  nullable=False, unique=True)
    run_id:           Mapped[str] = mapped_column(String(36),  nullable=False, index=True)
    sequence_num:     Mapped[int] = mapped_column(Integer(),   nullable=False)
    event_type:       Mapped[str] = mapped_column(String(50),  nullable=False)
    timestamp_utc:    Mapped[str] = mapped_column(String(50),  nullable=False)
    agent_id:         Mapped[str] = mapped_column(String(255), nullable=False)
    payload_json:     Mapped[str] = mapped_column(Text(),      nullable=False)

    # Chain fields
    payload_hash:     Mapped[str] = mapped_column(String(64), nullable=False)
    prev_record_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    chain_hash:       Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    signature:        Mapped[str] = mapped_column(Text(),     nullable=False)

    # Composite index for fast chain retrieval
    __table_args__ = (
        Index("ix_run_sequence", "run_id", "sequence_num"),
    )