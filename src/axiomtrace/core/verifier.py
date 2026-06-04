from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Optional

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from .record import GENESIS_PREV_HASH, ProvenanceRecord
from .signer import verify_with_public_key


class RecordStatus(str, Enum):
    VALID        = "VALID"
    INVALID      = "INVALID"
    UNVERIFIABLE = "UNVERIFIABLE"


@dataclass
class RecordVerification:
    sequence_num:   int
    record_id:      str
    event_type:     str
    status:         RecordStatus
    failure_reason: Optional[str] = None

    def is_valid(self) -> bool:
        return self.status == RecordStatus.VALID


@dataclass
class VerificationResult:
    run_id:         str
    total_records:  int
    valid_count:    int
    first_failure:  Optional[int]
    chain_intact:   bool
    record_results: list[RecordVerification] = field(default_factory=list)

    def summary(self) -> str:
        if self.chain_intact:
            return (
                f"✓ {self.total_records} records verified  "
                f"✓ chain intact  "
                f"✓ signatures valid"
            )
        return (
            f"✕ chain broken at record {self.first_failure}  "
            f"{self.valid_count}/{self.total_records} records valid"
        )


class ChainVerifier:

    def __init__(self, public_key: Ed25519PublicKey) -> None:
        self._public_key = public_key

    def verify(self, records: list[ProvenanceRecord]) -> VerificationResult:
        if not records:
            return VerificationResult(
                run_id="unknown",
                total_records=0,
                valid_count=0,
                first_failure=None,
                chain_intact=True,
            )

        run_id          = str(records[0].run_id)
        results         = []
        valid_count     = 0
        first_failure   = None
        prev_chain_hash = GENESIS_PREV_HASH
        upstream_broken = False

        for record in records:
            rv = self._check_record(record, prev_chain_hash, upstream_broken)
            results.append(rv)

            if rv.is_valid():
                valid_count    += 1
                prev_chain_hash = record.chain_hash
            else:
                if first_failure is None:
                    first_failure = record.sequence_num
                upstream_broken = True

        return VerificationResult(
            run_id=run_id,
            total_records=len(records),
            valid_count=valid_count,
            first_failure=first_failure,
            chain_intact=(first_failure is None),
            record_results=results,
        )

    def _check_record(
        self,
        record: ProvenanceRecord,
        expected_prev_hash: str,
        upstream_broken: bool,
    ) -> RecordVerification:

        if upstream_broken:
            return RecordVerification(
                sequence_num=record.sequence_num,
                record_id=str(record.record_id),
                event_type=record.event_type.value,
                status=RecordStatus.UNVERIFIABLE,
                failure_reason="upstream record failed — chain link cannot be trusted",
            )

        # Check 1 — payload hash
        expected_payload_hash = record.compute_payload_hash()
        if record.payload_hash != expected_payload_hash:
            return RecordVerification(
                sequence_num=record.sequence_num,
                record_id=str(record.record_id),
                event_type=record.event_type.value,
                status=RecordStatus.INVALID,
                failure_reason=(
                    f"payload_hash mismatch — "
                    f"stored={record.payload_hash[:16]}…  "
                    f"computed={expected_payload_hash[:16]}…  "
                    f"(payload was altered)"
                ),
            )

        # Check 2 — prev hash continuity
        if record.prev_record_hash != expected_prev_hash:
            return RecordVerification(
                sequence_num=record.sequence_num,
                record_id=str(record.record_id),
                event_type=record.event_type.value,
                status=RecordStatus.INVALID,
                failure_reason=(
                    f"prev_record_hash mismatch — "
                    f"stored={record.prev_record_hash[:16]}…  "
                    f"expected={expected_prev_hash[:16]}…  "
                    f"(record inserted, deleted, or reordered)"
                ),
            )

        # Check 3 — chain hash
        expected_chain_hash = record.compute_chain_hash(expected_prev_hash)
        if record.chain_hash != expected_chain_hash:
            return RecordVerification(
                sequence_num=record.sequence_num,
                record_id=str(record.record_id),
                event_type=record.event_type.value,
                status=RecordStatus.INVALID,
                failure_reason=(
                    f"chain_hash mismatch — "
                    f"stored={record.chain_hash[:16]}…  "
                    f"computed={expected_chain_hash[:16]}…  "
                    f"(a field was altered after signing)"
                ),
            )

        # Check 4 — signature
        if not verify_with_public_key(self._public_key, record.chain_hash, record.signature):
            return RecordVerification(
                sequence_num=record.sequence_num,
                record_id=str(record.record_id),
                event_type=record.event_type.value,
                status=RecordStatus.INVALID,
                failure_reason=(
                    "signature invalid — signed by a different key, "
                    "or chain_hash altered after signing"
                ),
            )

        return RecordVerification(
            sequence_num=record.sequence_num,
            record_id=str(record.record_id),
            event_type=record.event_type.value,
            status=RecordStatus.VALID,
        )