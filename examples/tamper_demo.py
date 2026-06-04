"""
AxiomTrace — Phase 2 demo
Run with: $env:PYTHONPATH="src"; python examples/tamper_demo.py
"""

from axiomtrace.core import ChainVerifier
from axiomtrace.interceptors import TraceSession, traced_tool


# Define some tools — these represent what a real agent would call
@traced_tool
def web_search(query: str) -> str:
    # In a real agent this would call an API
    return f"3 results found for: {query}"

@traced_tool
def read_document(path: str) -> str:
    return f"Document contents of {path}: supply chain data..."

@traced_tool
def write_report(content: str, filename: str) -> str:
    return f"Report written to {filename}"


def print_result(label, result):
    print(f"\n{'─'*60}")
    print(f"  {label}")
    print(f"{'─'*60}")
    for rv in result.record_results:
        icon = "✓" if rv.status == "VALID" else ("✕" if rv.status == "INVALID" else "·")
        note = f"  ← {rv.failure_reason}" if rv.failure_reason else ""
        print(f"  {icon}  seq={rv.sequence_num}  {rv.event_type}{note}")
    print(f"\n  {result.summary()}")


# ── SCENARIO 1: Normal agent run ──────────────────────────────────────────────
print("\n" + "═"*60)
print("  AxiomTrace Phase 2 — Interceptor Demo")
print("═"*60)

with TraceSession(agent_id="supply-chain-agent",
                  metadata={"task": "analyze risk"}) as session:
    results  = web_search("port delays 2026")
    doc      = read_document("supplier_data.csv")
    report   = write_report("Risk is moderate", "risk_report.pdf")

result = session.verify()
print_result("SCENARIO 1 — normal run with 3 tool calls (should all pass)", result)

# Show what was recorded
print("\n  Records in chain:")
for r in session.records():
    if r.event_type.value == "TOOL_CALL":
        print(f"    tool={r.payload['tool_name']}  "
              f"input={list(r.payload['inputs'].values())[0]!r}  "
              f"success={r.payload['success']}  "
              f"duration={r.payload['duration_ms']}ms")


# ── SCENARIO 2: Tamper with a tool output ─────────────────────────────────────
records  = session.records()
tampered = list(records)
tampered[2] = tampered[2].model_copy(
    update={"payload": {**tampered[2].payload, "output": "INJECTED OUTPUT"}}
)

verifier = ChainVerifier(session._signer.public_key)
print_result("SCENARIO 2 — tool output tampered at seq=2 (should fail)", verifier.verify(tampered))


# ── SCENARIO 3: Error handling ────────────────────────────────────────────────
@traced_tool
def unstable_tool(x: int) -> int:
    if x > 5:
        raise ValueError(f"Input {x} is too large")
    return x * 2

import contextlib
with contextlib.suppress(ValueError):
    with TraceSession(agent_id="error-agent") as error_session:
        unstable_tool(3)   # succeeds
        unstable_tool(10)  # raises — gets recorded then propagates

error_result = error_session.verify()
print_result("SCENARIO 3 — run with tool error (chain should still be intact)", error_result)

print("\n  Tool call records in error run:")
for r in error_session.records():
    if r.event_type.value == "TOOL_CALL":
        print(f"    tool={r.payload['tool_name']}  "
              f"success={r.payload['success']}  "
              f"error={r.payload['error']}")