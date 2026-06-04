# Threat model

AxiomTrace makes specific, bounded guarantees. This document describes
exactly what it protects against and what it does not.

## What AxiomTrace guarantees

### Tamper detection after the fact
If any record in a chain is altered, deleted, reordered, or inserted after
the run completes, the verifier will detect it. This includes changes made
directly to the database by anyone including database administrators.

### Attribution integrity
The `agent_id`, `timestamp_utc`, `event_type`, and `sequence_num` fields
are included in the hash. Changing who did something, when, or in what order
is detectable.

### Signature non-repudiation
Each record is signed by the middleware's private key. A record that verifies
correctly was produced by a process that held the private key at the time of
the run.

### Append-only storage
The database trigger blocks UPDATE and DELETE. Records can only be added,
never modified or removed.

## What AxiomTrace does NOT guarantee

### Pre-interception behavior
The middleware intercepts tool calls at the Python function boundary. If an
agent constructs a false result before calling the tool function, the
middleware records the false result faithfully. AxiomTrace cannot verify
what happened inside the agent's reasoning process — only what crossed the
tool call boundary.

### LLM faithfulness
AxiomTrace records that an LLM was called with certain inputs and returned
certain outputs (as hashes). It does not verify that the LLM's response was
accurate, truthful, or appropriate.

### Key security
The security of the chain depends on the security of the private key. If the
private key is compromised, an attacker can forge valid signatures. Key
management (rotation, storage, access control) is outside AxiomTrace's scope.

### Real-time detection
AxiomTrace detects tampering when `verify` is called — not in real time.
It is a forensic tool, not an intrusion detection system.

### Network-level attacks
If an attacker intercepts tool call responses at the network level (before
they reach the Python process), the middleware will record the intercepted
response as legitimate.

## Attack scenarios

| Attack | Detected? | How |
|---|---|---|
| Database admin alters a record | Yes | chain_hash mismatch |
| Database admin deletes a record | Yes | prev_record_hash mismatch in next record |
| Database admin reorders records | Yes | prev_record_hash mismatch |
| Agent fabricates tool result in prompt | No | Happens before interception |
| Attacker without private key forges record | Yes | Signature invalid |
| Attacker with private key forges record | Partial | New records valid but won't match published checkpoints |
| Storage layer replaced entirely | Partial | Won't match external anchors if published |

## Recommended mitigations for known gaps

- **Key compromise** — rotate keys regularly, store in a secrets manager
  (AWS SSM, HashiCorp Vault), never commit to version control
- **Pre-interception fabrication** — combine with network-level logging
  (mTLS, service mesh) for defense in depth
- **Real-time detection** — run `axiomtrace verify` on a schedule (e.g.
  every 5 minutes via cron) and alert on failures