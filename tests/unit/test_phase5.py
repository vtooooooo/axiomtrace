"""
Phase 5 test suite.
Run with: $env:PYTHONPATH="src"; pytest tests/unit/test_phase5.py -v
"""

import pytest
from fastapi.testclient import TestClient

from axiomtrace.api.main import app, override_ledger, reset_ledger
from axiomtrace.core import EventType
from axiomtrace.interceptors import TraceSession, traced_tool
from axiomtrace.storage import Ledger


@pytest.fixture(autouse=True)
def fresh_ledger(tmp_path):
    """
    Give every test a clean database.
    autouse=True means this runs automatically for every test in this file.
    """
    db_path = tmp_path / "test.db"
    ledger  = Ledger.create(f"sqlite:///{db_path}")
    override_ledger(ledger)
    yield ledger
    reset_ledger()


@pytest.fixture
def client():
    """TestClient lets us call the API without starting a real server."""
    return TestClient(app)


@pytest.fixture
def populated(fresh_ledger):
    """
    A ledger with two completed runs.
    Returns (ledger, run_id_1, run_id_2).
    """
    @traced_tool
    def search(q: str) -> str:
        return f"results: {q}"

    @traced_tool
    def summarize(text: str) -> str:
        return "summary"

    with TraceSession(agent_id="agent-1", ledger=fresh_ledger) as s1:
        search("supply chain")
        summarize("text")

    with TraceSession(agent_id="agent-2", ledger=fresh_ledger) as s2:
        search("port delays")

    return fresh_ledger, str(s1.run_id), str(s2.run_id)


# ── /health ───────────────────────────────────────────────────────────────────

class TestHealth:

    def test_health_returns_200(self, client):
        r = client.get("/health")
        assert r.status_code == 200

    def test_health_returns_ok(self, client):
        r = client.get("/health")
        assert r.json()["status"] == "ok"

    def test_health_returns_version(self, client):
        r = client.get("/health")
        assert "version" in r.json()


# ── GET /runs ─────────────────────────────────────────────────────────────────

class TestListRuns:

    def test_empty_database_returns_empty_list(self, client):
        r = client.get("/runs")
        assert r.status_code == 200
        assert r.json()["runs"] == []
        assert r.json()["total"] == 0

    def test_returns_all_runs(self, client, populated):
        _, run_id_1, run_id_2 = populated
        r = client.get("/runs")
        assert r.status_code == 200
        ids = [run["run_id"] for run in r.json()["runs"]]
        assert run_id_1 in ids
        assert run_id_2 in ids

    def test_total_matches_run_count(self, client, populated):
        r = client.get("/runs")
        assert r.json()["total"] == 2

    def test_runs_have_required_fields(self, client, populated):
        r    = client.get("/runs")
        run  = r.json()["runs"][0]
        assert "run_id"       in run
        assert "agent_id"     in run
        assert "status"       in run
        assert "record_count" in run

    def test_limit_parameter(self, client, populated):
        r = client.get("/runs?limit=1")
        assert r.json()["total"] == 1

    def test_completed_runs_show_success_status(self, client, populated):
        r       = client.get("/runs")
        statuses = [run["status"] for run in r.json()["runs"]]
        assert all(s == "success" for s in statuses)


# ── GET /runs/{run_id} ────────────────────────────────────────────────────────

class TestGetRun:

    def test_returns_run_metadata(self, client, populated):
        _, run_id, _ = populated
        r = client.get(f"/runs/{run_id}")
        assert r.status_code == 200
        assert r.json()["run_id"]   == run_id
        assert r.json()["agent_id"] == "agent-1"

    def test_returns_404_for_unknown_run(self, client):
        r = client.get("/runs/nonexistent-id")
        assert r.status_code == 404

    def test_record_count_is_correct(self, client, populated):
        _, run_id, _ = populated
        r = client.get(f"/runs/{run_id}")
        # RUN_START + 2 tools + RUN_END = 4
        assert r.json()["record_count"] == 4


# ── GET /runs/{run_id}/chain ──────────────────────────────────────────────────

class TestGetChain:

    def test_returns_all_records(self, client, populated):
        _, run_id, _ = populated
        r = client.get(f"/runs/{run_id}/chain")
        assert r.status_code == 200
        assert r.json()["total"] == 4

    def test_records_in_sequence_order(self, client, populated):
        _, run_id, _ = populated
        r       = client.get(f"/runs/{run_id}/chain")
        records = r.json()["records"]
        seqs    = [rec["sequence_num"] for rec in records]
        assert seqs == list(range(len(records)))

    def test_records_have_chain_fields(self, client, populated):
        _, run_id, _ = populated
        r      = client.get(f"/runs/{run_id}/chain")
        record = r.json()["records"][0]
        assert "chain_hash"       in record
        assert "prev_record_hash" in record
        assert "payload_hash"     in record
        assert "signature"        in record

    def test_first_record_is_run_start(self, client, populated):
        _, run_id, _ = populated
        r       = client.get(f"/runs/{run_id}/chain")
        first   = r.json()["records"][0]
        assert first["event_type"] == "RUN_START"

    def test_last_record_is_run_end(self, client, populated):
        _, run_id, _ = populated
        r     = client.get(f"/runs/{run_id}/chain")
        last  = r.json()["records"][-1]
        assert last["event_type"] == "RUN_END"

    def test_returns_404_for_unknown_run(self, client):
        r = client.get("/runs/bad-id/chain")
        assert r.status_code == 404

    def test_payload_is_included(self, client, populated):
        _, run_id, _ = populated
        r       = client.get(f"/runs/{run_id}/chain")
        records = r.json()["records"]
        tool_records = [rec for rec in records if rec["event_type"] == "TOOL_CALL"]
        assert len(tool_records) == 2
        assert "tool_name" in tool_records[0]["payload"]


# ── POST /runs/{run_id}/verify ────────────────────────────────────────────────

class TestVerifyChain:

    def test_clean_chain_returns_intact(self, client, populated):
        _, run_id, _ = populated
        r = client.post(f"/runs/{run_id}/verify")
        assert r.status_code == 200
        assert r.json()["chain_intact"] is True

    def test_verify_returns_correct_record_count(self, client, populated):
        _, run_id, _ = populated
        r = client.post(f"/runs/{run_id}/verify")
        assert r.json()["total_records"] == 4
        assert r.json()["valid_count"]   == 4

    def test_verify_first_failure_is_none_on_clean_chain(self, client, populated):
        _, run_id, _ = populated
        r = client.post(f"/runs/{run_id}/verify")
        assert r.json()["first_failure"] is None

    def test_verify_includes_summary_string(self, client, populated):
        _, run_id, _ = populated
        r = client.post(f"/runs/{run_id}/verify")
        assert "verified" in r.json()["summary"]

    def test_verify_includes_per_record_results(self, client, populated):
        _, run_id, _ = populated
        r       = client.post(f"/runs/{run_id}/verify")
        records = r.json()["records"]
        assert len(records) == 4
        assert all(rec["status"] == "VALID" for rec in records)

    def test_verify_detects_tampered_chain(self, client, populated, fresh_ledger):
        from sqlalchemy import text
        from sqlalchemy.orm import Session as DBSession

        _, run_id, _ = populated

        # Drop trigger and tamper
        with fresh_ledger._engine.connect() as conn:
            conn.execute(text("DROP TRIGGER IF EXISTS block_update_provenance"))
            conn.execute(text(
                "UPDATE provenance_records SET agent_id = 'attacker' "
                f"WHERE run_id = '{run_id}' AND sequence_num = 1"
            ))
            conn.commit()

        r = client.post(f"/runs/{run_id}/verify")
        assert r.status_code == 200
        assert r.json()["chain_intact"] is False
        assert r.json()["first_failure"] == 1

    def test_verify_returns_404_for_unknown_run(self, client):
        r = client.post("/runs/bad-id/verify")
        assert r.status_code == 404

    def test_verify_run_id_in_response(self, client, populated):
        _, run_id, _ = populated
        r = client.post(f"/runs/{run_id}/verify")
        assert r.json()["run_id"] == run_id