# ADR 001 — Ed25519 over HMAC-SHA256

## Status
Accepted

## Context
Every provenance record must be signed so that external parties can verify
the chain without access to the system that produced it. Two options were
considered: HMAC-SHA256 and Ed25519.

## Decision
Use Ed25519.

## Reasoning
HMAC-SHA256 is a symmetric scheme — the same key both signs and verifies.
To give an auditor the ability to verify the chain, you must give them the
secret key. A shared secret is no longer a secret. Any party with the key
can forge valid records.

Ed25519 is asymmetric. The private key signs. The public key verifies.
The public key can be published openly — posted in the README, embedded in
the export JSON, stored in the runs table. Any party can verify without
any access to the private key.

Ed25519 also has practical advantages: 32-byte keys, ~40x faster signing
than RSA-2048, no padding oracle attacks, constant-time implementation in
the Python cryptography library.

## Consequences
- The private key must be kept secret and managed carefully
- Key rotation requires re-signing existing records or accepting that old
  records verify against the old public key
- Verification requires the public key — it must be stored alongside the chain