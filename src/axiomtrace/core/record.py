from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from enum import Enum
from typing import Any
from uuid import UUID, uuid4

from pydantic import BaseModel, Field


class EventType(str, Enum):
    RUN_START        = "RUN_START"
    RUN_END          = "RUN_END"
    LLM_CALL         = "LLM_CALL"
    TOOL_CALL        = "TOOL_CALL"
    STATE_TRANSITION = "STATE_TRANSITION"
    HUMAN_APPROVAL   = "HUMAN_APPROVAL"
    ERROR            = "ERROR"


GENESIS_PREV_HASH = "0" * 64


class ProvenanceRecord(BaseModel):
    record_id:     UUID     = Field(default_factory=uuid4)
    run_id:        UUID
    sequence_num:  int      = Field(ge=0)
    event_type:    EventType
    timestamp_utc: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc)
    )
    agent_id: str
    payload: dict[str, Any] = Field(default_factory=dict)

    payload_hash:     str = Field(default="")
    prev_record_hash: str = Field(default="")
    chain_hash:       str = Field(default="")
    signature:        str = Field(default="")

    model_config = {"frozen": True}

    def canonical_bytes(self) -> bytes:
        canonical = {
            "agent_id":      self.agent_id,
            "event_type":    self.event_type.value,
            "payload":       self.payload,
            "sequence_num":  self.sequence_num,
            "timestamp_utc": self.timestamp_utc.isoformat(),
        }
        return json.dumps(
            canonical,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=True,
        ).encode("utf-8")

    def compute_payload_hash(self) -> str:
        return hashlib.sha256(self.canonical_bytes()).hexdigest()

    def compute_chain_hash(self, prev_hash: str) -> str:
        payload_hash = self.compute_payload_hash()
        combined = (prev_hash + payload_hash).encode("utf-8")
        return hashlib.sha256(combined).hexdigest()

    @property
    def is_genesis(self) -> bool:
        return self.sequence_num == 0