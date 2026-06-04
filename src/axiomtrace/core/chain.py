from __future__ import annotations

from typing import Any
from uuid import UUID

from .record import GENESIS_PREV_HASH, EventType, ProvenanceRecord
from .signer import Signer


class ChainBuilder:

    def __init__(self, run_id: UUID, signer: Signer) -> None:
        self.run_id = run_id
        self._signer = signer
        self._sequence_num: int = 0
        self._prev_hash: str = GENESIS_PREV_HASH
        self._records: list[ProvenanceRecord] = []

    def add_event(
        self,
        event_type: EventType,
        agent_id: str,
        payload: dict[str, Any] | None = None,
    ) -> ProvenanceRecord:
        payload = payload or {}

        partial = ProvenanceRecord(
            run_id=self.run_id,
            sequence_num=self._sequence_num,
            event_type=event_type,
            agent_id=agent_id,
            payload=payload,
        )

        payload_hash = partial.compute_payload_hash()
        chain_hash   = partial.compute_chain_hash(self._prev_hash)
        signature    = self._signer.sign(chain_hash)

        record = partial.model_copy(update={
            "payload_hash":     payload_hash,
            "prev_record_hash": self._prev_hash,
            "chain_hash":       chain_hash,
            "signature":        signature,
        })

        self._prev_hash    = chain_hash
        self._sequence_num += 1
        self._records.append(record)

        return record

    def records(self) -> list[ProvenanceRecord]:
        return list(self._records)

    def head_hash(self) -> str:
        return self._prev_hash

    def length(self) -> int:
        return self._sequence_num