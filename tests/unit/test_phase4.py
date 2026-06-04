"""
Phase 4 test suite.
Run with: $env:PYTHONPATH="src"; pytest tests/unit/test_phase4.py -v
"""

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from axiomtrace.cli.main import app
from axiomtrace.core import EventType
from axiomtrace.interceptors import TraceSession, traced_tool
from axiomtrace.storage import Ledger


runner = CliRunner()


@pytest.fixture
def db_path(tmp_path):
    """Return path to a fresh SQLite database file."""
    return str(tmp_path / "test.db")


@pytest.fixture
def db(db_path):
    """Return an open Ledger pointed at the temp database."""
    return Ledger.create(f"sqlite:///{db_path}")


@pytest.fixture
def populated_db(db, db_path):
    """
    A database with two completed runs already in it.
    Returns (db, db_path, run_id_1, run_id_2).
    """
    @traced_tool
    def search(query: str) -> str:
        return f"results: {query}"

    @traced_tool
    def summarize(text: str) -> str:
        return "summary"

    with TraceSession(agent_id="agent-1", ledger=db) as s1:
        search("supply chain risk")
        summarize("some text")

    with TraceSession(agent_id="agent-2", ledger=db) as s2:
        search("port delays")

    return db, db_path, str(s1.run_id), str(s2.run_id)


# ── verify command ────────────────────────────────────────────────────────────

class TestVerifyCommand:

    def test_verify_passes_on_clean_chain(self, populated_db):
        _, db_path, run_id, _ = populated_db
        result = runner.invoke(app, [
            "verify", "--run-id", run_id, "--db", db_path
        ])
        assert result.exit_code == 0
        assert "PASSED" in result.output

    def test_verify_shows_record_count(self, populated_db):
        _, db_path, run_id, _ = populated_db
        result = runner.invoke(app, [
            "verify", "--run-id", run_id, "--db", db_path
        ])
        assert "records verified" in result.output

    def test_verify_fails_on_unknown_run_id(self, db_path):
        result = runner.invoke(app, [
            "verify", "--run-id", "nonexistent-id", "--db", db_path
        ])
        assert result.exit_code == 1
        assert "not found" in result.output

    def test_verify_fails_on_missing_database(self):
        result = runner.invoke(app, [
            "verify", "--run-id", "any-id", "--db", "nonexistent.db"
        ])
        assert result.exit_code == 1
        assert "not found" in result.output

    def test_verify_exit_code_0_on_success(self, populated_db):
        _, db_path, run_id, _ = populated_db
        result = runner.invoke(app, [
            "verify", "--run-id", run_id, "--db", db_path
        ])
        assert result.exit_code == 0

    def test_verify_exit_code_1_on_tampered_chain(self, db, db_path):
        """
        Build a run, tamper with the DB directly, verify fails.
        """
        from sqlalchemy import text
        from sqlalchemy.orm import Session as DBSession

        with TraceSession(agent_id="agent", ledger=db) as session:
            session.record_event(EventType.TOOL_CALL, {"tool": "x"})

        run_id = str(session.run_id)

        # Drop the trigger temporarily so we can tamper
        with db._engine.connect() as conn:
            conn.execute(text("DROP TRIGGER IF EXISTS block_update_provenance"))
            conn.execute(text(
                "UPDATE provenance_records SET agent_id = 'attacker' "
                "WHERE sequence_num = 1"
            ))
            conn.commit()

        result = runner.invoke(app, [
            "verify", "--run-id", run_id, "--db", db_path
        ])
        assert result.exit_code == 1
        assert "FAILED" in result.output

    def test_verify_shows_checkmarks_for_valid_records(self, populated_db):
        _, db_path, run_id, _ = populated_db
        result = runner.invoke(app, [
            "verify", "--run-id", run_id, "--db", db_path
        ])
        assert "seq=0" in result.output


# ── inspect command ───────────────────────────────────────────────────────────

class TestInspectCommand:

    def test_inspect_shows_run_id(self, populated_db):
        _, db_path, run_id, _ = populated_db
        result = runner.invoke(app, [
            "inspect", "--run-id", run_id, "--db", db_path
        ])
        assert result.exit_code == 0
        assert run_id in result.output

    def test_inspect_shows_agent_id(self, populated_db):
        _, db_path, run_id, _ = populated_db
        result = runner.invoke(app, [
            "inspect", "--run-id", run_id, "--db", db_path
        ])
        assert "agent-1" in result.output

    def test_inspect_shows_event_types(self, populated_db):
        _, db_path, run_id, _ = populated_db
        result = runner.invoke(app, [
            "inspect", "--run-id", run_id, "--db", db_path
        ])
        assert "RUN_START" in result.output
        assert "TOOL_CALL" in result.output
        assert "RUN_END"   in result.output

    def test_inspect_shows_tool_names(self, populated_db):
        _, db_path, run_id, _ = populated_db
        result = runner.invoke(app, [
            "inspect", "--run-id", run_id, "--db", db_path
        ])
        assert "search" in result.output

    def test_inspect_fails_on_unknown_run(self, db_path):
        result = runner.invoke(app, [
            "inspect", "--run-id", "bad-id", "--db", db_path
        ])
        assert result.exit_code == 1


# ── runs command ──────────────────────────────────────────────────────────────

class TestRunsCommand:

    def test_runs_lists_all_runs(self, populated_db):
        _, db_path, run_id_1, run_id_2 = populated_db
        result = runner.invoke(app, ["runs", "--db", db_path])
        assert result.exit_code == 0
        assert run_id_1 in result.output
        assert run_id_2 in result.output

    def test_runs_shows_agent_ids(self, populated_db):
        _, db_path, _, _ = populated_db
        result = runner.invoke(app, ["runs", "--db", db_path])
        assert "agent-1" in result.output
        assert "agent-2" in result.output

    def test_runs_shows_status(self, populated_db):
        _, db_path, _, _ = populated_db
        result = runner.invoke(app, ["runs", "--db", db_path])
        assert "success" in result.output

    def test_runs_empty_database(self, db_path):
        # Create an empty DB just by opening it
        Ledger.create(f"sqlite:///{db_path}")
        result = runner.invoke(app, ["runs", "--db", db_path])
        assert result.exit_code == 0
        assert "No runs found" in result.output

    def test_runs_respects_limit(self, db, db_path):
        for i in range(5):
            with TraceSession(agent_id=f"agent-{i}", ledger=db):
                pass

        result = runner.invoke(app, ["runs", "--db", db_path, "--limit", "3"])
        assert result.exit_code == 0
        # Should show 3 run IDs, not 5
        assert result.output.count("agent-") == 3


# ── export command ────────────────────────────────────────────────────────────

class TestExportCommand:

    def test_export_creates_json_file(self, populated_db, tmp_path):
        _, db_path, run_id, _ = populated_db
        out_file = str(tmp_path / "export.json")
        result   = runner.invoke(app, [
            "export", "--run-id", run_id, "--db", db_path, "--output", out_file
        ])
        assert result.exit_code == 0
        assert Path(out_file).exists()

    def test_export_json_is_valid(self, populated_db, tmp_path):
        _, db_path, run_id, _ = populated_db
        out_file = str(tmp_path / "export.json")
        runner.invoke(app, [
            "export", "--run-id", run_id, "--db", db_path, "--output", out_file
        ])
        doc = json.loads(Path(out_file).read_text(encoding="utf-8"))
        assert "records" in doc
        assert "run"     in doc
        assert doc["run"]["run_id"] == run_id

    def test_export_contains_all_records(self, populated_db, tmp_path):
        _, db_path, run_id, _ = populated_db
        out_file = str(tmp_path / "export.json")
        runner.invoke(app, [
            "export", "--run-id", run_id, "--db", db_path, "--output", out_file
        ])
        doc     = json.loads(Path(out_file).read_text(encoding="utf-8"))
        records = doc["records"]
        # RUN_START + 2 tools + RUN_END = 4
        assert len(records) == 4

    def test_export_contains_public_key(self, populated_db, tmp_path):
        _, db_path, run_id, _ = populated_db
        out_file = str(tmp_path / "export.json")
        runner.invoke(app, [
            "export", "--run-id", run_id, "--db", db_path, "--output", out_file
        ])
        doc = json.loads(Path(out_file).read_text(encoding="utf-8"))
        assert "public_key_pem" in doc["run"]
        assert "BEGIN PUBLIC KEY" in doc["run"]["public_key_pem"]

    def test_export_records_have_chain_fields(self, populated_db, tmp_path):
        _, db_path, run_id, _ = populated_db
        out_file = str(tmp_path / "export.json")
        runner.invoke(app, [
            "export", "--run-id", run_id, "--db", db_path, "--output", out_file
        ])
        doc     = json.loads(Path(out_file).read_text(encoding="utf-8"))
        first   = doc["records"][0]
        assert "chain_hash"       in first
        assert "prev_record_hash" in first
        assert "signature"        in first
        assert "payload_hash"     in first

    def test_export_fails_on_unknown_run(self, db_path, tmp_path):
        out_file = str(tmp_path / "export.json")
        result   = runner.invoke(app, [
            "export", "--run-id", "bad-id", "--db", db_path, "--output", out_file
        ])
        assert result.exit_code == 1