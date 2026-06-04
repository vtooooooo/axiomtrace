"""
Phase 1 test suite.
Run with: PYTHONPATH=src pytest tests/unit/test_phase1.py -v
"""

from datetime import datetime, timezone
from uuid import uuid4

import pytest

from axiomtrace.core import (
    ChainBuilder, ChainVerifier, EventType,
    ProvenanceRecord, Signer,
    GENESIS_PREV_HASH, RecordStatus,
)


# ── Fixtures ─────────────────────────────────────────────────────────────────

@pytest.fixture
def signer():
    return Signer.generate()

@pytest.fixture
def run_id():
    return uuid4()

@pytest.fixture
def builder(run_id, signer):
    return ChainBuilder(run_id=run_id, signer=signer)


def make_chain(builder, n=5):
    """Build a simple n-record chain."""
    records = []
    records.append(builder.add_event(
        EventType.RUN_START, "agent", {"goal": "test"}
    ))
    for i in range(1, n - 1):
        records.append(builder.add_event(
            EventType.TOOL_CALL, "agent",
            {"tool": f"tool_{i}", "output": f"result_{i}"}
        ))
    records.append(builder.add_event(
        EventType.RUN_END, "agent", {"status": "success"}
    ))
    return records


# ── ProvenanceRecord tests ────────────────────────────────────────────────────

class TestProvenanceRecord:

    def test_record_creates_correctly(self, run_id):
        r = ProvenanceRecord(
            run_id=run_id, sequence_num=0,
            event_type=EventType.RUN_START, agent_id="agent-1",
        )
        assert r.sequence_num == 0
        assert r.event_type == EventType.RUN_START
        assert r.payload == {}

    def test_payload_hash_is_deterministic(self, run_id):
        """Same record must produce same hash every time."""
        r = ProvenanceRecord(
            run_id=run_id, sequence_num=0,
            event_type=EventType.TOOL_CALL, agent_id="agent",
            payload={"tool": "search", "query": "test"},
        )
        assert r.compute_payload_hash() == r.compute_payload_hash()

    def test_different_payloads_give_different_hashes(self, run_id):
        fixed = datetime(2026, 1, 1, 12, 0, 0, tzinfo=timezone.utc)

        def h(payload):
            return ProvenanceRecord(
                run_id=run_id, sequence_num=0,
                event_type=EventType.TOOL_CALL, agent_id="agent",
                payload=payload, timestamp_utc=fixed,
            ).compute_payload_hash()

        assert h({"q": "a"}) != h({"q": "b"})

    def test_key_order_does_not_matter(self, run_id):
        """Payloads with same data but different key order must hash identically."""
        fixed = datetime(2026, 1, 1, 12, 0, 0, tzinfo=timezone.utc)

        def h(payload):
            return ProvenanceRecord(
                run_id=run_id, sequence_num=0,
                event_type=EventType.TOOL_CALL, agent_id="agent",
                payload=payload, timestamp_utc=fixed,
            ).compute_payload_hash()

        assert h({"z": 1, "a": 2}) == h({"a": 2, "z": 1})

    def test_record_is_immutable(self, run_id):
        r = ProvenanceRecord(
            run_id=run_id, sequence_num=0,
            event_type=EventType.RUN_START, agent_id="agent",
        )
        with pytest.raises(Exception):
            r.sequence_num = 99

    def test_genesis_flag(self, run_id):
        r0 = ProvenanceRecord(run_id=run_id, sequence_num=0,
                              event_type=EventType.RUN_START, agent_id="a")
        r1 = ProvenanceRecord(run_id=run_id, sequence_num=1,
                              event_type=EventType.LLM_CALL, agent_id="a")
        assert r0.is_genesis is True
        assert r1.is_genesis is False


# ── Signer tests ──────────────────────────────────────────────────────────────

class TestSigner:

    def test_two_generated_keys_are_different(self):
        s1 = Signer.generate()
        s2 = Signer.generate()
        assert s1.public_key_pem() != s2.public_key_pem()

    def test_sign_and_verify(self, signer):
        sig = signer.sign("some_chain_hash")
        assert signer.verify("some_chain_hash", sig) is True

    def test_wrong_hash_fails_verify(self, signer):
        sig = signer.sign("correct_hash")
        assert signer.verify("wrong_hash", sig) is False

    def test_tampered_signature_fails(self, signer):
        sig = signer.sign("hash")
        bad = sig[:-4] + "XXXX"
        assert signer.verify("hash", bad) is False

    def test_different_key_cannot_verify(self):
        s1 = Signer.generate()
        s2 = Signer.generate()
        sig = s1.sign("hash_value")
        assert s2.verify("hash_value", sig) is False

    def test_pem_roundtrip(self, signer, tmp_path):
        signer.save_private_key(tmp_path / "private.pem")
        loaded = Signer.from_private_key_file(tmp_path / "private.pem")
        sig = loaded.sign("test")
        assert loaded.verify("test", sig) is True

    def test_signature_is_base64url(self, signer):
        import re
        sig = signer.sign("any_hash")
        # base64url: only A-Z a-z 0-9 - _  (no + / = characters)
        assert re.match(r'^[A-Za-z0-9\-_]+$', sig), f"Not base64url: {sig}"


# ── ChainBuilder tests ────────────────────────────────────────────────────────

class TestChainBuilder:

    def test_first_record_uses_genesis_prev_hash(self, builder):
        r = builder.add_event(EventType.RUN_START, "agent")
        assert r.sequence_num == 0
        assert r.prev_record_hash == GENESIS_PREV_HASH

    def test_sequence_numbers_increment(self, builder):
        r0 = builder.add_event(EventType.RUN_START,  "agent")
        r1 = builder.add_event(EventType.LLM_CALL,   "agent")
        r2 = builder.add_event(EventType.TOOL_CALL,  "agent")
        assert r0.sequence_num == 0
        assert r1.sequence_num == 1
        assert r2.sequence_num == 2

    def test_each_record_references_previous(self, builder):
        r0 = builder.add_event(EventType.RUN_START, "agent")
        r1 = builder.add_event(EventType.LLM_CALL,  "agent")
        r2 = builder.add_event(EventType.TOOL_CALL, "agent")
        # This is THE core guarantee
        assert r1.prev_record_hash == r0.chain_hash
        assert r2.prev_record_hash == r1.chain_hash

    def test_all_records_share_run_id(self, builder, run_id):
        records = make_chain(builder, n=4)
        for r in records:
            assert r.run_id == run_id

    def test_every_record_is_signed(self, builder):
        records = make_chain(builder, n=5)
        for r in records:
            assert len(r.signature) > 0

    def test_all_chain_hashes_unique(self, builder):
        records = make_chain(builder, n=8)
        hashes = [r.chain_hash for r in records]
        assert len(set(hashes)) == len(hashes)


# ── ChainVerifier tests ───────────────────────────────────────────────────────

class TestChainVerifier:

    def test_clean_chain_passes(self, builder, signer):
        records = make_chain(builder, n=6)
        result = ChainVerifier(signer.public_key).verify(records)
        assert result.chain_intact is True
        assert result.valid_count == 6
        assert result.first_failure is None

    def test_empty_chain_passes(self, signer):
        result = ChainVerifier(signer.public_key).verify([])
        assert result.chain_intact is True

    def test_wrong_public_key_fails_at_record_0(self, builder):
        records = make_chain(builder, n=4)
        wrong_signer = Signer.generate()
        result = ChainVerifier(wrong_signer.public_key).verify(records)
        assert result.chain_intact is False
        assert result.first_failure == 0


# ── Tamper scenario tests ─────────────────────────────────────────────────────

class TestTamperScenarios:
    """Every attack vector must be detected."""

    def test_payload_altered(self, builder, signer):
        records = make_chain(builder, n=5)
        tampered = list(records)
        # Change the tool output in record 2
        new_payload = {**tampered[2].payload, "output": "INJECTED"}
        tampered[2] = tampered[2].model_copy(update={"payload": new_payload})

        result = ChainVerifier(signer.public_key).verify(tampered)
        assert result.chain_intact is False
        assert result.first_failure == 2
        assert "payload" in result.record_results[2].failure_reason

    def test_record_deleted(self, builder, signer):
        records = make_chain(builder, n=5)
        # Delete record 2 — hiding evidence of a tool call
        without_2 = [r for r in records if r.sequence_num != 2]

        result = ChainVerifier(signer.public_key).verify(without_2)
        assert result.chain_intact is False
        # Record 3 now sees wrong prev_hash (points to record 2 which is gone)
        assert result.first_failure == 3

    def test_record_reordered(self, builder, signer):
        records = make_chain(builder, n=5)
        # Swap records 1 and 2
        reordered = [records[0], records[2], records[1], records[3], records[4]]

        result = ChainVerifier(signer.public_key).verify(reordered)
        assert result.chain_intact is False
        # records[2] has prev_hash pointing to records[1], not records[0]
        assert result.first_failure == 2

    def test_record_duplicated(self, builder, signer):
        records = make_chain(builder, n=5)
        with_dup = [records[0], records[1], records[1], records[2], records[3], records[4]]

        result = ChainVerifier(signer.public_key).verify(with_dup)
        assert result.chain_intact is False

    def test_agent_id_altered(self, builder, signer):
        records = make_chain(builder, n=4)
        tampered = list(records)
        tampered[1] = tampered[1].model_copy(update={"agent_id": "attacker"})

        result = ChainVerifier(signer.public_key).verify(tampered)
        assert result.chain_intact is False
        assert result.first_failure == 1

    def test_timestamp_altered(self, builder, signer):
        records = make_chain(builder, n=4)
        tampered = list(records)
        fake_time = datetime(2020, 1, 1, tzinfo=timezone.utc)
        tampered[1] = tampered[1].model_copy(update={"timestamp_utc": fake_time})

        result = ChainVerifier(signer.public_key).verify(tampered)
        assert result.chain_intact is False
        assert result.first_failure == 1

    def test_downstream_records_marked_unverifiable(self, builder, signer):
        records = make_chain(builder, n=6)
        tampered = list(records)
        new_payload = {**tampered[2].payload, "tool": "TAMPERED"}
        tampered[2] = tampered[2].model_copy(update={"payload": new_payload})

        result = ChainVerifier(signer.public_key).verify(tampered)
        assert result.record_results[2].status == RecordStatus.INVALID
        for i in range(3, 6):
            assert result.record_results[i].status == RecordStatus.UNVERIFIABLE

    def test_summary_shows_checkmarks_on_valid(self, builder, signer):
        records = make_chain(builder, n=4)
        result = ChainVerifier(signer.public_key).verify(records)
        assert "✓" in result.summary()

    def test_summary_shows_failure_location(self, builder, signer):
        records = make_chain(builder, n=5)
        tampered = list(records)
        new_payload = {**tampered[1].payload, "output": "BAD"}
        tampered[1] = tampered[1].model_copy(update={"payload": new_payload})
        result = ChainVerifier(signer.public_key).verify(tampered)
        assert "✕" in result.summary()
        assert "1" in result.summary()