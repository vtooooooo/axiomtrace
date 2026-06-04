# ADR 002 — Hash chain over Merkle tree

## Status
Accepted

## Context
Provenance records need to be linked so that insertion, deletion, and
reordering of records is detectable. Two structures were considered:
a linear hash chain and a Merkle tree.

## Decision
Use a linear hash chain.

## Reasoning
A Merkle tree allows efficient proof that a specific record exists in a
set without revealing all records. This is valuable for privacy-preserving
audits of large datasets. It is not needed here — the verifier always
reads the complete chain for a single run.

A linear hash chain is simpler to implement, simpler to verify, and simpler
to explain to a compliance officer. Each record contains exactly one
reference: the hash of the previous record. The verification algorithm
is a single linear pass. There are no tree traversals, no proof paths,
no sibling hashes.

The analogy to Git commits (which also use a linear hash chain) makes the
design immediately understandable to any software engineer.

## Consequences
- Verification is O(n) — linear in the number of records
- There is no efficient way to prove a single record's membership without
  reading the whole chain
- Parallel agent runs cannot be merged into a single chain without a
  supervisor record — each run has its own independent chain