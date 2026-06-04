# ADR 003 — SQLite for development, PostgreSQL for production

## Status
Accepted

## Context
The ledger needs a database backend. Two options were considered for the
default development experience: SQLite and PostgreSQL.

## Decision
Use SQLite as the default for development and testing. Use PostgreSQL
for production deployments.

## Reasoning
SQLite requires zero configuration — no server, no credentials, no Docker
container. A developer can clone the repository and run tests immediately
with no setup. This lowers the barrier to contribution significantly.

SQLite also supports triggers, which means the append-only immutability
guarantee is enforced at the database level in development too — not just
in production. The test suite runs against SQLite and proves the triggers
work correctly.

PostgreSQL is used in production because it handles concurrent writes
correctly, supports connection pooling, and is the standard for production
Python applications.

SQLAlchemy abstracts the difference. Switching from SQLite to PostgreSQL
requires changing one environment variable: AXIOMTRACE_DB.

## Consequences
- SQLite does not support concurrent writes well — not suitable for
  production with multiple API workers
- The trigger syntax differs between SQLite and PostgreSQL — both are
  implemented in the codebase
- Tests run fast (SQLite in-memory) without any external dependencies