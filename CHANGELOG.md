# Changelog

All notable changes to AxiomTrace are documented here.
Format follows [Keep a Changelog](https://keepachangelog.com/en/1.0.0/).
Versioning follows [Semantic Versioning](https://semver.org/).

## [0.1.0] — 2026-06-04

### Added
- `ProvenanceRecord` — immutable, hash-linked event model
- `ChainBuilder` — Ed25519-signed hash chain construction
- `ChainVerifier` — standalone tamper detection with per-record reporting
- `TraceSession` — context manager for agent run lifecycle
- `@traced_tool` — decorator for automatic tool call recording
- OpenAI and Anthropic SDK interceptors
- SQLAlchemy append-only ledger with trigger-enforced immutability
- `AsyncWriter` — background queue for non-blocking storage writes
- CLI: `verify`, `inspect`, `runs`, `export` commands
- FastAPI REST API with OpenAPI documentation
- Docker Compose for local deployment
- 123 tests across 5 phases