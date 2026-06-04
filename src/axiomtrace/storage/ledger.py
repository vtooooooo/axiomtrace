from __future__ import annotations

import json
from typing import Optional
from uuid import UUID

from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import Session

from axiomtrace.core import EventType, ProvenanceRecord
from .models import Base, ProvenanceRecordRow, RunRecord


class Ledger:
    """
    Append-only storage for provenance records.

    Usage:
        ledger = Ledger.create(db_url="sqlite:///axiomtrace.db")

        # Write
        ledger.insert(record)

        # Read back for verification
        records = ledger.load_chain(run_id)
        result  = ChainVerifier(public_key).verify(records)
    """

    def __init__(self, db_url: str) -> None:
        self._engine = create_engine(
            db_url,
            # echo=True prints every SQL statement — useful for debugging,
            # turn off in production
            echo=False,
        )
        # Create all tables if they don't exist
        Base.metadata.create_all(self._engine)
        # Install the immutability trigger for SQLite
        self._install_sqlite_trigger()

    @classmethod
    def create(cls, db_url: str) -> "Ledger":
        """Factory method — preferred way to create a Ledger."""
        return cls(db_url)

    # ------------------------------------------------------------------
    # Write path
    # ------------------------------------------------------------------

    def insert(self, record: ProvenanceRecord) -> None:
        """
        Insert one ProvenanceRecord.
        Raises if a record with the same record_id already exists.
        """
        row = _record_to_row(record)
        with Session(self._engine) as session:
            session.add(row)
            session.commit()

    def insert_batch(self, records: list[ProvenanceRecord]) -> None:
        """
        Insert multiple records in one transaction.
        More efficient than calling insert() in a loop.
        """
        rows = [_record_to_row(r) for r in records]
        with Session(self._engine) as session:
            session.add_all(rows)
            session.commit()

    def upsert_run(
        self,
        run_id:         str,
        agent_id:       str,
        status:         str,
        public_key_pem: str,
        metadata:       dict,
        end_time=None,
        record_count:   int = 0,
    ) -> None:
        """
        Create or update the run metadata row.
        Called by TraceSession on open (status=running) and close (status=success/error).
        """
        with Session(self._engine) as session:
            existing = session.get(RunRecord, run_id)
            if existing is None:
                from datetime import datetime, timezone
                row = RunRecord(
                    run_id=run_id,
                    agent_id=agent_id,
                    status=status,
                    public_key_pem=public_key_pem,
                    metadata_json=json.dumps(metadata),
                    record_count=record_count,
                )
                session.add(row)
            else:
                existing.status       = status
                existing.end_time     = end_time
                existing.record_count = record_count
            session.commit()

    # ------------------------------------------------------------------
    # Read path
    # ------------------------------------------------------------------

    def load_chain(self, run_id: str) -> list[ProvenanceRecord]:
        """
        Load all records for a run in sequence order.
        Returns ProvenanceRecord objects ready for ChainVerifier.
        """
        with Session(self._engine) as session:
            stmt = (
                select(ProvenanceRecordRow)
                .where(ProvenanceRecordRow.run_id == run_id)
                .order_by(ProvenanceRecordRow.sequence_num)
            )
            rows = session.execute(stmt).scalars().all()
            return [_row_to_record(row) for row in rows]

    def load_run(self, run_id: str) -> Optional[RunRecord]:
        """Load run metadata."""
        with Session(self._engine) as session:
            return session.get(RunRecord, run_id)

    def list_runs(self, limit: int = 50) -> list[RunRecord]:
        """List recent runs, newest first."""
        with Session(self._engine) as session:
            stmt = (
                select(RunRecord)
                .order_by(RunRecord.start_time.desc())
                .limit(limit)
            )
            return list(session.execute(stmt).scalars().all())

    def record_count(self, run_id: str) -> int:
        """How many records exist for this run."""
        return len(self.load_chain(run_id))

    # ------------------------------------------------------------------
    # Immutability trigger (SQLite version for tests)
    # ------------------------------------------------------------------

    def _install_sqlite_trigger(self) -> None:
        """
        Install UPDATE and DELETE triggers on provenance_records for SQLite.

        SQLite supports triggers natively. For PostgreSQL, the equivalent
        trigger is added in the Alembic migration (Phase 5).

        This means: even in test environments using SQLite, the immutability
        guarantee is enforced at the database level.
        """
        # Only install for SQLite
        if "sqlite" not in str(self._engine.url):
            return

        with self._engine.connect() as conn:
            conn.execute(text("""
                CREATE TRIGGER IF NOT EXISTS block_update_provenance
                BEFORE UPDATE ON provenance_records
                BEGIN
                    SELECT RAISE(ABORT, 'provenance_records is append-only: UPDATE is not permitted');
                END
            """))
            conn.execute(text("""
                CREATE TRIGGER IF NOT EXISTS block_delete_provenance
                BEFORE DELETE ON provenance_records
                BEGIN
                    SELECT RAISE(ABORT, 'provenance_records is append-only: DELETE is not permitted');
                END
            """))
            conn.commit()


# ------------------------------------------------------------------
# Conversion helpers
# ------------------------------------------------------------------

def _record_to_row(record: ProvenanceRecord) -> ProvenanceRecordRow:
    """Convert a ProvenanceRecord domain object to a database row."""
    return ProvenanceRecordRow(
        record_id=        str(record.record_id),
        run_id=           str(record.run_id),
        sequence_num=     record.sequence_num,
        event_type=       record.event_type.value,
        timestamp_utc=    record.timestamp_utc.isoformat(),
        agent_id=         record.agent_id,
        payload_json=     json.dumps(record.payload, sort_keys=True),
        payload_hash=     record.payload_hash,
        prev_record_hash= record.prev_record_hash,
        chain_hash=       record.chain_hash,
        signature=        record.signature,
    )


def _row_to_record(row: ProvenanceRecordRow) -> ProvenanceRecord:
    """Convert a database row back to a ProvenanceRecord domain object."""
    from datetime import datetime
    from uuid import UUID

    return ProvenanceRecord(
        record_id=        UUID(row.record_id),
        run_id=           UUID(row.run_id),
        sequence_num=     row.sequence_num,
        event_type=       EventType(row.event_type),
        timestamp_utc=    datetime.fromisoformat(row.timestamp_utc),
        agent_id=         row.agent_id,
        payload=          json.loads(row.payload_json),
        payload_hash=     row.payload_hash,
        prev_record_hash= row.prev_record_hash,
        chain_hash=       row.chain_hash,
        signature=        row.signature,
    )