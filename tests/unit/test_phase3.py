"""
Phase 3 test suite.
Run with: $env:PYTHONPATH="src"; pytest tests/unit/test_phase3.py -v
"""

import pytest

from axiomtrace.core import ChainVerifier, EventType
from axiomtrace.interceptors import TraceSession, traced_tool
from axiomtrace.storage import Ledger


@pytest.fixture
def db(tmp_path):
    """
    Fresh in-memory SQLite ledger for each test.
    tmp_path is a pytest built-in that gives a unique temp directory.
    We use a file-based SQLite so triggers work correctly.
    """
    db_path = tmp_path / "test.db"
    return Ledger.create(f"sqlite:///{db_path}")


# ── Ledger write and read tests ───────────────────────────────────────────────

class TestLedger:

    def test_insert_and_load_chain(self, db):
        with TraceSession(agent_id="test-agent", ledger=db) as session:
            session.record_event(EventType.TOOL_CALL, {"tool": "search"})
            session.record_event(EventType.LLM_CALL,  {"model": "gpt-4o"})

        run_id  = str(session.run_id)
        records = db.load_chain(run_id)

        assert len(records) == 4  # RUN_START + 2 events + RUN_END

    def test_records_loaded_in_sequence_order(self, db):
        with TraceSession(agent_id="test-agent", ledger=db) as session:
            session.record_event(EventType.TOOL_CALL, {"tool": "a"})
            session.record_event(EventType.TOOL_CALL, {"tool": "b"})
            session.record_event(EventType.TOOL_CALL, {"tool": "c"})

        records = db.load_chain(str(session.run_id))
        seqs = [r.sequence_num for r in records]
        assert seqs == list(range(len(records)))

    def test_chain_verifies_after_load(self, db):
        with TraceSession(agent_id="test-agent", ledger=db) as session:
            session.record_event(EventType.TOOL_CALL, {"tool": "search"})
            session.record_event(EventType.LLM_CALL,  {"model": "gpt-4o"})

        records    = db.load_chain(str(session.run_id))
        public_key = session._signer.public_key
        result     = ChainVerifier(public_key).verify(records)

        assert result.chain_intact is True
        assert result.valid_count == 4

    def test_payload_survives_roundtrip(self, db):
        payload = {
            "tool": "web_search",
            "query": "supply chain risk 2026",
            "results": 42,
            "success": True,
        }
        with TraceSession(agent_id="test-agent", ledger=db) as session:
            session.record_event(EventType.TOOL_CALL, payload)

        records = db.load_chain(str(session.run_id))
        tool_record = [r for r in records if r.event_type == EventType.TOOL_CALL][0]

        assert tool_record.payload["tool"]    == "web_search"
        assert tool_record.payload["query"]   == "supply chain risk 2026"
        assert tool_record.payload["results"] == 42
        assert tool_record.payload["success"] is True

    def test_all_chain_fields_survive_roundtrip(self, db):
        with TraceSession(agent_id="test-agent", ledger=db) as session:
            session.record_event(EventType.TOOL_CALL, {"tool": "x"})

        in_memory = session.records()
        from_db   = db.load_chain(str(session.run_id))

        assert len(in_memory) == len(from_db)
        for mem, disk in zip(in_memory, from_db):
            assert mem.chain_hash       == disk.chain_hash
            assert mem.prev_record_hash == disk.prev_record_hash
            assert mem.payload_hash     == disk.payload_hash
            assert mem.signature        == disk.signature

    def test_record_count(self, db):
        with TraceSession(agent_id="test-agent", ledger=db) as session:
            session.record_event(EventType.TOOL_CALL, {})
            session.record_event(EventType.TOOL_CALL, {})

        assert db.record_count(str(session.run_id)) == 4

    def test_run_metadata_stored(self, db):
        meta = {"env": "test", "version": "1.0"}
        with TraceSession(
            agent_id="test-agent",
            metadata=meta,
            ledger=db,
        ) as session:
            pass

        run = db.load_run(str(session.run_id))
        assert run is not None
        assert run.agent_id == "test-agent"
        assert run.status   == "success"

    def test_multiple_runs_stored_separately(self, db):
        with TraceSession(agent_id="agent-1", ledger=db) as s1:
            s1.record_event(EventType.TOOL_CALL, {"tool": "a"})

        with TraceSession(agent_id="agent-2", ledger=db) as s2:
            s2.record_event(EventType.TOOL_CALL, {"tool": "b"})
            s2.record_event(EventType.TOOL_CALL, {"tool": "c"})

        chain1 = db.load_chain(str(s1.run_id))
        chain2 = db.load_chain(str(s2.run_id))

        assert len(chain1) == 3   # RUN_START + 1 + RUN_END
        assert len(chain2) == 4   # RUN_START + 2 + RUN_END

    def test_chains_do_not_mix(self, db):
        with TraceSession(agent_id="agent-1", ledger=db) as s1:
            s1.record_event(EventType.TOOL_CALL, {})

        with TraceSession(agent_id="agent-2", ledger=db) as s2:
            s2.record_event(EventType.TOOL_CALL, {})

        for r in db.load_chain(str(s1.run_id)):
            assert str(r.run_id) == str(s1.run_id)

        for r in db.load_chain(str(s2.run_id)):
            assert str(r.run_id) == str(s2.run_id)


# ── Immutability trigger tests ────────────────────────────────────────────────

class TestImmutability:

    def test_update_is_blocked_by_trigger(self, db):
        from sqlalchemy import text
        from sqlalchemy.orm import Session as DBSession

        with TraceSession(agent_id="test-agent", ledger=db) as session:
            pass

        with pytest.raises(Exception, match="append-only"):
            with DBSession(db._engine) as s:
                s.execute(text(
                    "UPDATE provenance_records SET agent_id = 'attacker' "
                    "WHERE sequence_num = 0"
                ))
                s.commit()

    def test_delete_is_blocked_by_trigger(self, db):
        from sqlalchemy import text
        from sqlalchemy.orm import Session as DBSession

        with TraceSession(agent_id="test-agent", ledger=db) as session:
            pass

        with pytest.raises(Exception, match="append-only"):
            with DBSession(db._engine) as s:
                s.execute(text("DELETE FROM provenance_records WHERE sequence_num = 0"))
                s.commit()


# ── AsyncWriter tests ─────────────────────────────────────────────────────────

class TestAsyncWriter:

    def test_enqueue_and_flush(self, db, tmp_path):
        from axiomtrace.core import ChainBuilder, Signer
        from axiomtrace.storage import AsyncWriter
        from uuid import uuid4

        signer  = Signer.generate()
        builder = ChainBuilder(run_id=uuid4(), signer=signer)
        writer  = AsyncWriter(ledger=db, flush_interval_ms=50)
        writer.start()

        r0 = builder.add_event(EventType.RUN_START,  "agent", {"goal": "test"})
        r1 = builder.add_event(EventType.TOOL_CALL,  "agent", {"tool": "x"})
        r2 = builder.add_event(EventType.RUN_END,    "agent", {"status": "ok"})

        writer.enqueue(r0)
        writer.enqueue(r1)
        writer.enqueue(r2)

        writer.stop()   # flushes and joins the thread

        loaded = db.load_chain(str(builder.run_id))
        assert len(loaded) == 3

    def test_force_flush(self, db):
        from axiomtrace.core import ChainBuilder, Signer
        from axiomtrace.storage import AsyncWriter
        from uuid import uuid4

        signer  = Signer.generate()
        builder = ChainBuilder(run_id=uuid4(), signer=signer)
        writer  = AsyncWriter(ledger=db, flush_interval_ms=10000)
        writer.start()

        r = builder.add_event(EventType.RUN_START, "agent", {})
        writer.enqueue(r)

        # Without force_flush this would sit in the queue for 10 seconds
        writer.force_flush()

        loaded = db.load_chain(str(builder.run_id))
        assert len(loaded) == 1
        writer.stop()

    def test_queue_size_decreases_after_flush(self, db):
        from axiomtrace.core import ChainBuilder, Signer
        from axiomtrace.storage import AsyncWriter
        from uuid import uuid4

        signer  = Signer.generate()
        builder = ChainBuilder(run_id=uuid4(), signer=signer)
        writer  = AsyncWriter(ledger=db, flush_interval_ms=10000)
        writer.start()

        for i in range(5):
            r = builder.add_event(EventType.TOOL_CALL, "agent", {"i": i})
            writer.enqueue(r)

        assert writer.queue_size() == 5
        writer.force_flush()
        assert writer.queue_size() == 0
        writer.stop()


# ── Integration test — full flow ──────────────────────────────────────────────

class TestFullIntegration:

    def test_traced_tool_with_ledger(self, db):
        @traced_tool
        def search(query: str) -> str:
            return f"results for {query}"

        @traced_tool
        def summarize(text: str) -> str:
            return "summary"

        with TraceSession(agent_id="agent", ledger=db) as session:
            search("supply chain")
            summarize("some text")

        # Load from DB and verify
        records    = db.load_chain(str(session.run_id))
        public_key = session._signer.public_key
        result     = ChainVerifier(public_key).verify(records)

        assert result.chain_intact is True
        assert result.valid_count  == 4  # START + 2 tools + END

    def test_error_run_stored_correctly(self, db):
        with pytest.raises(RuntimeError):
            with TraceSession(agent_id="agent", ledger=db) as session:
                raise RuntimeError("agent failed")

        records = db.load_chain(str(session.run_id))
        assert len(records) == 2   # RUN_START + ERROR

        last = records[-1]
        assert last.event_type == EventType.ERROR
        assert last.payload["status"] == "error"