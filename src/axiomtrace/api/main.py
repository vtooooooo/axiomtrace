"""
AxiomTrace REST API
===================
Endpoints:
    GET  /health
    GET  /runs
    GET  /runs/{run_id}
    GET  /runs/{run_id}/chain
    POST /runs/{run_id}/verify
"""

from __future__ import annotations

import os
from typing import Any, Optional

from fastapi import Depends, FastAPI, HTTPException
from pydantic import BaseModel

from axiomtrace.core import ChainVerifier
from axiomtrace.core.signer import load_public_key_pem
from axiomtrace.storage import Ledger


# ─────────────────────────────────────────────────────────────────────────────
# App setup
# ─────────────────────────────────────────────────────────────────────────────

app = FastAPI(
    title="AxiomTrace",
    description="Cryptographically verifiable execution records for AI agents.",
    version="0.1.0",
)


# ─────────────────────────────────────────────────────────────────────────────
# Dependency injection — one shared Ledger instance
# ─────────────────────────────────────────────────────────────────────────────

_ledger: Optional[Ledger] = None


def get_ledger() -> Ledger:
    """
    FastAPI dependency that returns the shared Ledger instance.

    The database URL is read from the AXIOMTRACE_DB environment variable.
    Falls back to a local SQLite file for development.

    In tests, this dependency is overridden with a fresh in-memory ledger.
    """
    global _ledger
    if _ledger is None:
        db_url = os.getenv("AXIOMTRACE_DB", "sqlite:///axiomtrace.db")
        _ledger = Ledger.create(db_url)
    return _ledger


def override_ledger(ledger: Ledger):
    """
    Replace the shared ledger. Used in tests to inject a fresh database.
    Call reset_ledger() after the test to clean up.
    """
    global _ledger
    _ledger = ledger


def reset_ledger():
    """Reset the shared ledger to None so the next request creates a fresh one."""
    global _ledger
    _ledger = None


# ─────────────────────────────────────────────────────────────────────────────
# Response models
# ─────────────────────────────────────────────────────────────────────────────

class HealthResponse(BaseModel):
    status: str
    version: str


class RunSummary(BaseModel):
    run_id:       str
    agent_id:     str
    status:       str
    record_count: int
    start_time:   Optional[str]
    end_time:     Optional[str]


class RunListResponse(BaseModel):
    runs:  list[RunSummary]
    total: int


class RecordResponse(BaseModel):
    record_id:        str
    run_id:           str
    sequence_num:     int
    event_type:       str
    timestamp_utc:    str
    agent_id:         str
    payload:          dict[str, Any]
    payload_hash:     str
    prev_record_hash: str
    chain_hash:       str
    signature:        str


class ChainResponse(BaseModel):
    run_id:  str
    records: list[RecordResponse]
    total:   int


class RecordVerificationResponse(BaseModel):
    sequence_num:   int
    record_id:      str
    event_type:     str
    status:         str
    failure_reason: Optional[str]


class VerifyResponse(BaseModel):
    run_id:         str
    chain_intact:   bool
    total_records:  int
    valid_count:    int
    first_failure:  Optional[int]
    summary:        str
    records:        list[RecordVerificationResponse]


# ─────────────────────────────────────────────────────────────────────────────
# Endpoints
# ─────────────────────────────────────────────────────────────────────────────

@app.get("/health", response_model=HealthResponse)
def health():
    """Health check. Returns 200 if the API is running."""
    return HealthResponse(status="ok", version="0.1.0")


@app.get("/runs", response_model=RunListResponse)
def list_runs(
    limit:  int    = 20,
    ledger: Ledger = Depends(get_ledger),
):
    """List recent agent runs, newest first."""
    run_list = ledger.list_runs(limit=limit)
    summaries = [
        RunSummary(
            run_id=       r.run_id,
            agent_id=     r.agent_id,
            status=       r.status,
            record_count= r.record_count,
            start_time=   r.start_time.isoformat() if r.start_time else None,
            end_time=     r.end_time.isoformat()   if r.end_time   else None,
        )
        for r in run_list
    ]
    return RunListResponse(runs=summaries, total=len(summaries))


@app.get("/runs/{run_id}", response_model=RunSummary)
def get_run(
    run_id: str,
    ledger: Ledger = Depends(get_ledger),
):
    """Get metadata for a specific run."""
    run = ledger.load_run(run_id)
    if run is None:
        raise HTTPException(status_code=404, detail=f"Run not found: {run_id}")
    return RunSummary(
        run_id=       run.run_id,
        agent_id=     run.agent_id,
        status=       run.status,
        record_count= run.record_count,
        start_time=   run.start_time.isoformat() if run.start_time else None,
        end_time=     run.end_time.isoformat()   if run.end_time   else None,
    )


@app.get("/runs/{run_id}/chain", response_model=ChainResponse)
def get_chain(
    run_id: str,
    ledger: Ledger = Depends(get_ledger),
):
    """
    Get all provenance records for a run.
    Returns every record in sequence order with all chain fields.
    """
    run = ledger.load_run(run_id)
    if run is None:
        raise HTTPException(status_code=404, detail=f"Run not found: {run_id}")

    records = ledger.load_chain(run_id)
    return ChainResponse(
        run_id=  run_id,
        total=   len(records),
        records= [
            RecordResponse(
                record_id=        str(r.record_id),
                run_id=           str(r.run_id),
                sequence_num=     r.sequence_num,
                event_type=       r.event_type.value,
                timestamp_utc=    r.timestamp_utc.isoformat(),
                agent_id=         r.agent_id,
                payload=          r.payload,
                payload_hash=     r.payload_hash,
                prev_record_hash= r.prev_record_hash,
                chain_hash=       r.chain_hash,
                signature=        r.signature,
            )
            for r in records
        ],
    )


@app.post("/runs/{run_id}/verify", response_model=VerifyResponse)
def verify_chain(
    run_id: str,
    ledger: Ledger = Depends(get_ledger),
):
    """
    Verify the integrity of a provenance chain.

    Recomputes every hash and checks every signature from scratch.
    Returns detailed per-record results plus an overall verdict.
    Exit: 200 always — check chain_intact in the response body.
    """
    run = ledger.load_run(run_id)
    if run is None:
        raise HTTPException(status_code=404, detail=f"Run not found: {run_id}")

    if not run.public_key_pem:
        raise HTTPException(status_code=422, detail="No public key stored for this run.")

    records    = ledger.load_chain(run_id)
    public_key = load_public_key_pem(run.public_key_pem.encode())
    result     = ChainVerifier(public_key).verify(records)

    return VerifyResponse(
        run_id=        run_id,
        chain_intact=  result.chain_intact,
        total_records= result.total_records,
        valid_count=   result.valid_count,
        first_failure= result.first_failure,
        summary=       result.summary(),
        records=       [
            RecordVerificationResponse(
                sequence_num=   rv.sequence_num,
                record_id=      rv.record_id,
                event_type=     rv.event_type,
                status=         rv.status.value,
                failure_reason= rv.failure_reason,
            )
            for rv in result.record_results
        ],
    )