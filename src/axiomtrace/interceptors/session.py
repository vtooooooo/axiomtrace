from __future__ import annotations

import traceback
from contextvars import ContextVar
from datetime import datetime, timezone
from typing import Any, Optional
from uuid import UUID, uuid4

from axiomtrace.core import (
    ChainBuilder,
    ChainVerifier,
    EventType,
    ProvenanceRecord,
    Signer,
    VerificationResult,
)

_current_session: ContextVar[Optional["TraceSession"]] = ContextVar(
    "_current_session", default=None
)


def get_current_session() -> Optional["TraceSession"]:
    return _current_session.get()


class TraceSession:
    """
    Context manager for one agent run.

    Basic usage (in-memory only):
        with TraceSession(agent_id="my-agent") as session:
            result = my_agent.run("do something")
        print(session.verify().summary())

    With persistent storage:
        from axiomtrace.storage import Ledger
        ledger = Ledger.create("sqlite:///axiomtrace.db")

        with TraceSession(agent_id="my-agent", ledger=ledger) as session:
            result = my_agent.run("do something")

        # Records are now in the database
        # Reload and verify later:
        records = ledger.load_chain(str(session.run_id))
    """

    def __init__(
        self,
        agent_id:  str,
        run_id:    Optional[UUID]  = None,
        metadata:  Optional[dict]  = None,
        ledger:    Optional[Any]   = None,  # Ledger | None
    ) -> None:
        self.agent_id  = agent_id
        self.run_id    = run_id or uuid4()
        self.metadata  = metadata or {}
        self._ledger   = ledger

        self._signer  = Signer.generate()
        self._builder = ChainBuilder(run_id=self.run_id, signer=self._signer)

        self._start_time: Optional[datetime] = None
        self._end_time:   Optional[datetime] = None
        self._token: Any = None

    def __enter__(self) -> "TraceSession":
        self._start_time = datetime.now(timezone.utc)
        self._token = _current_session.set(self)

        self._builder.add_event(
            event_type=EventType.RUN_START,
            agent_id=self.agent_id,
            payload={
                "run_id":   str(self.run_id),
                "metadata": self.metadata,
            },
        )

        # Register the run in the database if ledger is attached
        if self._ledger is not None:
            self._ledger.upsert_run(
                run_id=         str(self.run_id),
                agent_id=       self.agent_id,
                status=         "running",
                public_key_pem= self._signer.public_key_pem().decode(),
                metadata=       self.metadata,
            )

        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> bool:
        self._end_time = datetime.now(timezone.utc)

        if exc_type is None:
            self._builder.add_event(
                event_type=EventType.RUN_END,
                agent_id=self.agent_id,
                payload={
                    "status":      "success",
                    "duration_ms": self._duration_ms(),
                },
            )
        else:
            self._builder.add_event(
                event_type=EventType.ERROR,
                agent_id=self.agent_id,
                payload={
                    "status":        "error",
                    "error_type":    exc_type.__name__,
                    "error_message": str(exc_val),
                    "traceback":     traceback.format_exc(),
                    "duration_ms":   self._duration_ms(),
                },
            )

        # Persist all records to the database if ledger is attached
        if self._ledger is not None:
            records = self._builder.records()
            self._ledger.insert_batch(records)
            self._ledger.upsert_run(
                run_id=         str(self.run_id),
                agent_id=       self.agent_id,
                status=         "success" if exc_type is None else "error",
                public_key_pem= self._signer.public_key_pem().decode(),
                metadata=       self.metadata,
                end_time=       self._end_time,
                record_count=   len(records),
            )

        _current_session.reset(self._token)
        return False

    def record_event(
        self,
        event_type: EventType,
        payload:    Optional[dict] = None,
    ) -> ProvenanceRecord:
        return self._builder.add_event(
            event_type=event_type,
            agent_id=self.agent_id,
            payload=payload or {},
        )

    def records(self) -> list[ProvenanceRecord]:
        return self._builder.records()

    def verify(self) -> VerificationResult:
        verifier = ChainVerifier(self._signer.public_key)
        return verifier.verify(self._builder.records())

    def public_key_pem(self) -> bytes:
        return self._signer.public_key_pem()

    def _duration_ms(self) -> int:
        if self._start_time is None or self._end_time is None:
            return 0
        delta = self._end_time - self._start_time
        return int(delta.total_seconds() * 1000)