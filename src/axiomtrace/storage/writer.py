from __future__ import annotations

import threading
import time
from typing import Optional

from axiomtrace.core import ProvenanceRecord
from .ledger import Ledger


class AsyncWriter:
    """
    Background queue that writes ProvenanceRecords to a Ledger
    without blocking the agent.

    The agent calls enqueue() on the hot path — this takes microseconds.
    A background daemon thread drains the queue every flush_interval_ms
    and writes records to the ledger in batches.

    Usage:
        ledger = Ledger.create("sqlite:///axiomtrace.db")
        writer = AsyncWriter(ledger)
        writer.start()

        # In your agent:
        writer.enqueue(record)

        # On shutdown:
        writer.stop()   # flushes remaining records and stops the thread
    """

    def __init__(
        self,
        ledger:            Ledger,
        flush_interval_ms: int = 100,
    ) -> None:
        self._ledger            = ledger
        self._flush_interval_ms = flush_interval_ms
        self._queue:  list[ProvenanceRecord] = []
        self._lock    = threading.Lock()
        self._thread: Optional[threading.Thread] = None
        self._running = False
        self._errors: list[Exception] = []

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    def start(self) -> None:
        """Start the background flush thread."""
        if self._running:
            return
        self._running = True
        self._thread  = threading.Thread(
            target=self._flush_loop,
            daemon=True,   # daemon=True means the thread dies when the main process exits
            name="axiomtrace-writer",
        )
        self._thread.start()

    def stop(self) -> None:
        """
        Stop the background thread.
        Flushes all remaining queued records before stopping.
        Call this on application shutdown.
        """
        self._running = False
        if self._thread is not None:
            self._thread.join(timeout=5.0)
        # Final flush — catch anything that arrived after the last interval
        self._flush()

    # ------------------------------------------------------------------
    # Hot path
    # ------------------------------------------------------------------

    def enqueue(self, record: ProvenanceRecord) -> None:
        """
        Add a record to the queue.
        Returns immediately — does not wait for the database write.
        Thread-safe.
        """
        with self._lock:
            self._queue.append(record)

    def enqueue_batch(self, records: list[ProvenanceRecord]) -> None:
        """Add multiple records to the queue at once."""
        with self._lock:
            self._queue.extend(records)

    # ------------------------------------------------------------------
    # Background thread
    # ------------------------------------------------------------------

    def _flush_loop(self) -> None:
        """Runs in the background thread. Wakes up every flush_interval_ms."""
        while self._running:
            time.sleep(self._flush_interval_ms / 1000.0)
            self._flush()

    def _flush(self) -> None:
        """Drain the queue and write to the ledger."""
        with self._lock:
            if not self._queue:
                return
            batch = list(self._queue)
            self._queue.clear()

        try:
            self._ledger.insert_batch(batch)
        except Exception as e:
            # Never crash the background thread — log the error and continue
            self._errors.append(e)

    # ------------------------------------------------------------------
    # Status
    # ------------------------------------------------------------------

    def queue_size(self) -> int:
        """How many records are waiting to be flushed."""
        with self._lock:
            return len(self._queue)

    def pending_errors(self) -> list[Exception]:
        """Errors that occurred during background flushes."""
        return list(self._errors)

    def force_flush(self) -> None:
        """Immediately write all queued records. Useful in tests."""
        self._flush()