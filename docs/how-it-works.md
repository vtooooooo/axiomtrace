# How AxiomTrace works

## The core problem

An AI agent's execution trace is produced by the same process being audited.
There is no external witness. The agent can hallucinate a tool call result,
silently skip a step, or return a cached value as fresh — and the resulting
log will look identical to a correct execution.

Existing tools solve observability (what happened) but not non-repudiation
(proof that it happened that way and was not altered).

## The hash chain

Every agent event becomes a `ProvenanceRecord`. Each record contains:

- The event data (tool name, inputs, outputs, model name, token counts)
- A SHA-256 hash of all meaningful fields (`payload_hash`)
- The `chain_hash` of the previous record (`prev_record_hash`)
- A new `chain_hash` = SHA-256(prev_record_hash + payload_hash)
- An Ed25519 signature of the chain_hash

This creates a linked structure identical in principle to a Git commit graph.
Changing any field in any record changes that record's `chain_hash`, which
breaks the `prev_record_hash` of every subsequent record.

## Why Ed25519

HMAC-SHA256 would also produce tamper-evident records — but HMAC requires
sharing the secret key with anyone who wants to verify. Ed25519 is asymmetric:
the private key signs, the public key verifies. You publish the public key.
Anyone can verify. Nobody can forge without the private key.

## The append-only ledger

Records are stored in PostgreSQL or SQLite with two layers of immutability:

1. **Application layer** — the `Ledger` class only ever calls INSERT, never
   UPDATE or DELETE
2. **Database layer** — a trigger blocks UPDATE and DELETE at the database
   level. Even a direct SQL connection cannot alter records without dropping
   the trigger first, which requires superuser access and leaves its own trace.

## The verification algorithm

Given a list of ProvenanceRecords and a public key, the verifier checks for
each record in sequence:

1. Recompute `payload_hash` from scratch — does it match the stored value?
2. Does `prev_record_hash` equal the `chain_hash` of the previous record?
3. Recompute `chain_hash` — does it match the stored value?
4. Verify the Ed25519 signature against the public key

If any check fails, all subsequent records are marked UNVERIFIABLE. The
verifier reports the exact sequence number where the chain broke.

## What the middleware intercepts

The `@traced_tool` decorator wraps any Python function. Before the function
runs: capture inputs. After it returns: capture outputs and duration. The
agent code is not modified.

The LLM patch replaces `openai.chat.completions.create` with a wrapper that
calls the real function and then records model name, token counts, and a hash
of the response content.

The agent never writes to the chain directly. The middleware owns all writes.