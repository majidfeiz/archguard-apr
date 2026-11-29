"""Fail-closed loading for the prospective V2 ordinals 3-8 continuation."""

from __future__ import annotations

import hashlib
import io
import json
import stat
import zipfile
from dataclasses import dataclass, replace
from decimal import Decimal
from pathlib import Path
from typing import cast

from archguard.domain.canonical import canonical_json
from archguard.domain.v2_execution import (
    BudgetLedger,
    ExecutionResult,
    ProviderFailureRecord,
)
from archguard.infrastructure.json_codec import unique_object
from archguard.infrastructure.v2_evidence import load_checkpoint, validate_source_free
from archguard.infrastructure.v2_protocol import FrozenProtocol, load_frozen_protocol
from archguard.infrastructure.v2_scientific_history import validate_frozen_scientific_history

PRIOR_PROTOCOL = "5a110f57dc86e1b4e932bf81e5905a71da65253ab93ed2b68f323f16bd681e05"
PROPOSAL = "1c72398b18afa1c1b7a3958db2a79dcca338bf66d0757565bfa4c9ca98ec0daa"
CONTINUATION_PROTOCOL = "1502fe2f7af575e2868f6f3c0a821ba54ec9c4083502a24dc3cbc79e773b5056"
CARRIED_CHECKPOINT = "425c5e1ce487a6579bbaaa656e7c756865a5152bad9eca99082bbce5b6e7e3c8"
COST_ADMISSION = "b0ea4559564f58f438f38bcd4aa2e23d5a83350379e69fbbde71dd0afe38531c"
CONTINUATION_READINESS = "d0c03d04564cd5c23baf98ea8859c836e54601d951146253c48092100e1f1401"
CHECK_ONLY_EVIDENCE = "674b4014623e67276d978860cb2527ef40f342f4f2bfed61290aabf58e38fde7"
CHECK_ONLY_RUN_ID = 46158855114
CHECK_ONLY_ZIP_SHA256 = "6d6304e38caeedb03f8121c53c616a298d2ed7ac14d85ba175a5f4a1b92fec95"
CHECK_ONLY_MEMBER_SHA256 = "cfb5e4837ebe43973d9992c321c82fe8117c514b541c17b4df3a6ffa896e52c2"
CHECK_ONLY_MEMBER = "amended-micro-pilot-readiness.json"
AUTHORIZATION = "AUTHORIZE_V2_CONTINUATION_ORDINALS_3_TO_8_USD_1"
REMAINING_ORDINALS = (3, 4, 5, 6, 7, 8)
REMAINING_ORDER = (
    "PySnooper-2:GRAPH_CONSTRAINTS",
    "PySnooper-2:FULL_ARCHGUARD",
    "PySnooper-3:BASELINE",
    "PySnooper-3:GRAPH_ONLY",
    "PySnooper-3:GRAPH_CONSTRAINTS",
    "PySnooper-3:FULL_ARCHGUARD",
)


@dataclass(frozen=True)
class ContinuationState:
    protocol: FrozenProtocol
    ledger: BudgetLedger
    results: tuple[ExecutionResult, ...]
    failures: tuple[ProviderFailureRecord, ...]


def validate_check_only_artifact(path: Path) -> bytes:
    raw = path.read_bytes()
    _expect_hash(raw, CHECK_ONLY_ZIP_SHA256, "check-only artifact")
    try:
        archive = zipfile.ZipFile(io.BytesIO(raw))
    except zipfile.BadZipFile:
        raise ValueError("invalid check-only artifact ZIP") from None
    infos = archive.infolist()
    if len(infos) != 1 or infos[0].filename != CHECK_ONLY_MEMBER:
        raise ValueError("check-only artifact membership mismatch")
    info = infos[0]
    mode = (info.external_attr >> 16) & 0o170000
    if (
        info.is_dir()
        or mode not in {0, stat.S_IFREG}
        or info.compress_type not in {zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED}
        or info.file_size > 64 * 1024
        or info.compress_size <= 0
        or info.file_size > max(1024, info.compress_size * 20)
    ):
        raise ValueError("unsafe check-only artifact member")
    member = archive.read(info)
    _expect_hash(member, CHECK_ONLY_MEMBER_SHA256, "check-only artifact member")
    readiness = _canonical(member, require_fingerprint=True)
    if not (
        readiness.get("protocol_fingerprint") == PRIOR_PROTOCOL
        and readiness.get("provider_calls_executed") == 0
        and readiness.get("scientific_executions") == 0
        and readiness.get("status") == "READY"
    ):
        raise ValueError("check-only readiness binding mismatch")
    return member


def load_continuation(root: Path) -> ContinuationState:
    root = root.resolve()
    validate_frozen_scientific_history(root)
    protocol = _canonical(
        (root / "research/v2/protocol/ordinals-3-8-continuation.json").read_bytes(),
        require_fingerprint=True,
    )
    carried = _canonical(
        (root / "research/v2/checkpoints/ordinals-3-8-carried.json").read_bytes(),
        require_fingerprint=True,
    )
    cost = _canonical(
        (root / "research/v2/readiness/ordinals-3-8-cost-admission.json").read_bytes(),
        require_fingerprint=True,
    )
    readiness = _canonical(
        (root / "research/v2/readiness/ordinals-3-8-continuation-readiness.json").read_bytes(),
        require_fingerprint=True,
    )
    check_only = _canonical(
        (root / "research/v2/evidence/check-only-run-46158855114.json").read_bytes(),
        require_fingerprint=True,
    )
    _validate_artifacts(protocol, carried, cost, readiness, check_only)
    historical_path = root / "research/v2/evidence/scientific-run-1/checkpoint.json"
    historical_raw = historical_path.read_bytes()
    _expect_hash(
        historical_raw,
        str(carried["historical_checkpoint_sha256"]),
        "historical scientific checkpoint",
    )
    historical, results, failures = load_checkpoint(historical_path)
    if not (
        historical.completed_ordinals == (1,)
        and historical.failed_attempt_ordinals == (2,)
        and historical.provider_request_attempts == 2
        and historical.accepted_provider_calls == 1
        and historical.observed_cost_usd == Decimal("0.0432275")
    ):
        raise ValueError("historical checkpoint cannot seed continuation")
    ledger = BudgetLedger(
        completed_ordinals=(1,),
        attrition_ordinals=(2,),
        provider_request_attempts=2,
        accepted_provider_calls=1,
        infrastructure_failures=1,
        observed_cost_usd=Decimal("0.0432275"),
        historical_unknown_cost_reserve_usd=Decimal("0.1175"),
    )
    base = load_frozen_protocol(root)
    return ContinuationState(
        replace(
            base,
            fingerprint=CONTINUATION_PROTOCOL,
            readiness_fingerprint=CONTINUATION_READINESS,
        ),
        ledger,
        results,
        failures,
    )


def _validate_artifacts(
    protocol: dict[str, object],
    carried: dict[str, object],
    cost: dict[str, object],
    readiness: dict[str, object],
    check_only: dict[str, object],
) -> None:
    if not (
        protocol.get("fingerprint") == CONTINUATION_PROTOCOL
        and protocol.get("prior_protocol_fingerprint") == PRIOR_PROTOCOL
        and protocol.get("proposal_fingerprint") == PROPOSAL
        and protocol.get("authorization_token") == AUTHORIZATION
        and protocol.get("call_order") == list(REMAINING_ORDER)
        and protocol.get("maximum_new_provider_requests") == 6
        and protocol.get("maximum_primary_provider_requests") == 8
        and protocol.get("retries") == 0
        and protocol.get("parallel_calls") is False
        and protocol.get("outcome_based_continuation") is False
        and protocol.get("model_snapshot") == "gpt-5.4-2026-03-05"
    ):
        raise ValueError("continuation protocol mismatch")
    if not (
        carried.get("fingerprint") == CARRIED_CHECKPOINT
        and carried.get("completed_ordinals") == [1]
        and carried.get("attrition_ordinals") == [2]
        and carried.get("next_ordinal") == 3
        and carried.get("provider_request_attempts") == 2
        and carried.get("reliably_accepted_provider_calls") == 1
        and carried.get("completed_scientific_executions") == 1
        and carried.get("observed_cost_usd") == "0.0432275"
        and carried.get("historical_unknown_cost_reserve_usd") == "0.1175"
        and carried.get("protocol_fingerprint") == CONTINUATION_PROTOCOL
    ):
        raise ValueError("carried continuation checkpoint mismatch")
    if not (
        cost.get("fingerprint") == COST_ADMISSION
        and cost.get("historical_observed_cost_usd") == "0.0432275"
        and cost.get("historical_unknown_cost_reserve_usd") == "0.1175"
        and cost.get("future_reservation_usd") == "0.7050"
        and cost.get("conservative_total_maximum_usd") == "0.8657275"
        and cost.get("absolute_ceiling_usd") == "1.0000"
        and cost.get("admission_status") == "ADMITTED"
    ):
        raise ValueError("continuation cost admission mismatch")
    if not (
        readiness.get("fingerprint") == CONTINUATION_READINESS
        and readiness.get("V2_ORDINALS_3_TO_8_CONTINUATION_READY") is True
        and readiness.get("remaining_ordinals") == list(REMAINING_ORDINALS)
        and readiness.get("maximum_new_provider_requests") == 6
        and readiness.get("provider_calls_executed") == 0
        and readiness.get("scientific_executions") == 0
        and readiness.get("blocker_codes") == []
    ):
        raise ValueError("continuation readiness mismatch")
    if not (
        check_only.get("fingerprint") == CHECK_ONLY_EVIDENCE
        and check_only.get("run_id") == CHECK_ONLY_RUN_ID
        and check_only.get("artifact_zip_sha256") == CHECK_ONLY_ZIP_SHA256
        and check_only.get("artifact_member_sha256") == CHECK_ONLY_MEMBER_SHA256
        and check_only.get("provider_calls") == 0
        and check_only.get("scientific_executions") == 0
    ):
        raise ValueError("check-only evidence mismatch")


def _canonical(raw: bytes, *, require_fingerprint: bool) -> dict[str, object]:
    try:
        value = json.loads(raw.decode("utf-8"), object_pairs_hook=unique_object)
    except (UnicodeDecodeError, ValueError):
        raise ValueError("continuation artifact is not unique-key UTF-8 JSON") from None
    if not isinstance(value, dict) or canonical_json(value) != raw:
        raise ValueError("continuation artifact is not canonical JSON")
    validate_source_free(value)
    if require_fingerprint:
        unsigned = {key: item for key, item in value.items() if key != "fingerprint"}
        expected = hashlib.sha256(canonical_json(unsigned)).hexdigest()
        if value.get("fingerprint") != expected:
            raise ValueError("continuation artifact fingerprint mismatch")
    return cast(dict[str, object], value)


def _expect_hash(raw: bytes, expected: str, label: str) -> None:
    if hashlib.sha256(raw).hexdigest() != expected:
        raise ValueError(f"{label} hash mismatch")
