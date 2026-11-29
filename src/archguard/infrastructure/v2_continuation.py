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
from archguard.domain.providers import ProviderResponseState
from archguard.domain.v2_execution import (
    BudgetLedger,
    ExecutionIdentity,
    ExecutionResult,
    ExecutionStatus,
    ProviderFailureRecord,
    StageStatus,
    TerminalClassification,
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
LEGACY_AUTHORIZATION = "AUTHORIZE_V2_CONTINUATION_ORDINALS_3_TO_8_USD_1"
REMAINING_ORDINALS = (3, 4, 5, 6, 7, 8)
REMAINING_ORDER = (
    "PySnooper-2:GRAPH_CONSTRAINTS",
    "PySnooper-2:FULL_ARCHGUARD",
    "PySnooper-3:BASELINE",
    "PySnooper-3:GRAPH_ONLY",
    "PySnooper-3:GRAPH_CONSTRAINTS",
    "PySnooper-3:FULL_ARCHGUARD",
)

TERMINAL_PRIOR_PROTOCOL = CONTINUATION_PROTOCOL
TERMINAL_CONTINUATION_PROTOCOL = "c33f2f79f5107bded529d92e30142846af30d313a6a27138d90a906f85819fb4"
TERMINAL_CARRIED_CHECKPOINT = "df1ee9f2cde4c0eca26f253260028fba322d47d700dce584f458655a1e1498d3"
TERMINAL_COST_ADMISSION = "df4f9737912931d6281e351eb877b3eb5bcad8abc17cf28c5ed7cac3d2c8082c"
TERMINAL_READINESS = "476e2dd4d60c82ec07ac60a01ac4975c4610e3a475f6476698cf2158f314971c"
TERMINAL_HISTORY = "6ed61f0c9582074e5b0aebd02f59b3bc80d2def97af8ddabd1be03ba69c138d8"
TERMINAL_AUTHORIZATION = "AUTHORIZE_V2_CONTINUATION_ORDINALS_4_TO_8_USD_1"
AUTHORIZATION = TERMINAL_AUTHORIZATION
TERMINAL_REMAINING_ORDINALS = (4, 5, 6, 7, 8)
SOURCE_ARCHIVE_SHA256 = "cc9a22b7a053e495c94c33faea14fb13a84ee40cd15860eba3da621a6584b888"
PREFLIGHT_ARCHIVE_SHA256 = "7431b763239331f2ac1e940a699ed4a02e8de9e033d9a3755b8b82ff0cda228a"
INNER_ARCHIVE_SHA256 = "5cb4d603a16fb84146e0068db48145b7c4f669d9a1856419bea0f692ddcba8ae"
SOURCE_PREFIX = "archguard-v2-evidence/"
SOURCE_MEMBERS = frozenset(
    {
        "SHA256SUMS",
        "aggregate-result.json",
        "attrition-report.json",
        "checkpoint.json",
        "cleanup-report.json",
        "cost-token-ledger.json",
        "execution-01.json",
        "fairness-report.json",
        "run-manifest.json",
    }
)


@dataclass(frozen=True)
class ContinuationState:
    protocol: FrozenProtocol
    ledger: BudgetLedger
    results: tuple[ExecutionResult, ...]
    failures: tuple[ProviderFailureRecord, ...]


def validate_terminal_outcome_archives(source: Path, preflight: Path) -> None:
    source_raw = source.read_bytes()
    preflight_raw = preflight.read_bytes()
    _expect_hash(source_raw, SOURCE_ARCHIVE_SHA256, "scientific source-free artifact")
    _expect_hash(preflight_raw, PREFLIGHT_ARCHIVE_SHA256, "scientific preflight artifact")
    outer = _safe_archive(source_raw, "scientific source-free artifact")
    expected_outer = {SOURCE_PREFIX + name for name in SOURCE_MEMBERS} | {
        "v2-micro-pilot-evidence.zip"
    }
    if set(outer) != expected_outer:
        raise ValueError("scientific source-free artifact membership mismatch")
    inner_raw = outer["v2-micro-pilot-evidence.zip"]
    _expect_hash(inner_raw, INNER_ARCHIVE_SHA256, "inner scientific evidence")
    inner = _safe_archive(inner_raw, "inner scientific evidence")
    if set(inner) != SOURCE_MEMBERS:
        raise ValueError("inner scientific evidence membership mismatch")
    for name in SOURCE_MEMBERS - {"SHA256SUMS"}:
        if outer[SOURCE_PREFIX + name] != inner[name]:
            raise ValueError("outer and inner scientific evidence differ")
        if name.endswith(".json"):
            _canonical(inner[name], require_fingerprint=False)
    _validate_sums(inner)
    checkpoint = _canonical(inner["checkpoint.json"], require_fingerprint=True)
    ledger = cast(dict[str, object], checkpoint.get("ledger"))
    failures = cast(list[object], checkpoint.get("provider_failures"))
    if not (
        checkpoint.get("provider_request_attempts") == 3
        and checkpoint.get("accepted_provider_calls") == 2
        and ledger.get("completed_ordinals") == [1]
        and ledger.get("attrition_ordinals") == [2]
        and ledger.get("failed_attempt_ordinals") == [3]
        and ledger.get("observed_cost_usd") == "0.1111875"
        and len(failures) == 2
    ):
        raise ValueError("scientific checkpoint authoritative state mismatch")
    ordinal_three = cast(dict[str, object], failures[1])
    diagnostic = cast(dict[str, object], ordinal_three.get("diagnostic"))
    if not (
        ordinal_three.get("response_state") == "INCOMPLETE_MAX_OUTPUT"
        and ordinal_three.get("input_tokens") == 15184
        and ordinal_three.get("output_tokens") == 2000
        and ordinal_three.get("observed_cost_usd") == "0.06796"
        and diagnostic.get("fingerprint")
        == "d52bafa51eb1f4c107b1ddc46f110e93aeb263811b43e09f36140088da20e450"
    ):
        raise ValueError("ordinal 3 evidence mismatch")
    preflight_members = _safe_archive(preflight_raw, "scientific preflight artifact")
    if set(preflight_members) != {
        "ordinals-3-8-continuation-readiness.json",
        "ordinals-3-8-cost-admission.json",
    }:
        raise ValueError("scientific preflight membership mismatch")
    for raw in preflight_members.values():
        value = _canonical(raw, require_fingerprint=True)
        if value.get("protocol_fingerprint") != TERMINAL_PRIOR_PROTOCOL:
            raise ValueError("scientific preflight protocol binding mismatch")


def _safe_archive(raw: bytes, label: str) -> dict[str, bytes]:
    try:
        archive = zipfile.ZipFile(io.BytesIO(raw))
    except zipfile.BadZipFile:
        raise ValueError(f"invalid {label} ZIP") from None
    infos = archive.infolist()
    if len(infos) != len({item.filename for item in infos}):
        raise ValueError(f"duplicate {label} member")
    result: dict[str, bytes] = {}
    for info in infos:
        mode = (info.external_attr >> 16) & 0o170000
        if (
            info.is_dir()
            or mode not in {0, stat.S_IFREG}
            or info.compress_type not in {zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED}
            or info.file_size > 16 * 1024 * 1024
            or info.compress_size <= 0
            or info.file_size > max(1024, info.compress_size * 20)
            or info.filename.startswith(("/", "\\"))
            or ".." in Path(info.filename).parts
        ):
            raise ValueError(f"unsafe {label} member")
        result[info.filename] = archive.read(info)
    return result


def _validate_sums(members: dict[str, bytes]) -> None:
    checked: set[str] = set()
    try:
        lines = members["SHA256SUMS"].decode("ascii").splitlines()
        for line in lines:
            expected, name = line.split("  ", 1)
            if name in checked or name not in members or name == "SHA256SUMS":
                raise ValueError
            _expect_hash(members[name], expected, "scientific evidence member")
            checked.add(name)
    except (UnicodeDecodeError, ValueError):
        raise ValueError("invalid scientific evidence checksums") from None
    if checked != set(members) - {"SHA256SUMS"}:
        raise ValueError("incomplete scientific evidence checksums")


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
        (root / "research/v2/protocol/ordinals-4-8-continuation.json").read_bytes(),
        require_fingerprint=True,
    )
    carried = _canonical(
        (root / "research/v2/checkpoints/ordinals-4-8-carried.json").read_bytes(),
        require_fingerprint=True,
    )
    cost = _canonical(
        (root / "research/v2/readiness/ordinals-4-8-cost-admission.json").read_bytes(),
        require_fingerprint=True,
    )
    readiness = _canonical(
        (root / "research/v2/readiness/ordinals-4-8-continuation-readiness.json").read_bytes(),
        require_fingerprint=True,
    )
    history = _canonical(
        (root / "research/v2/evidence/scientific-run-2-import.json").read_bytes(),
        require_fingerprint=True,
    )
    _validate_terminal_artifacts(protocol, carried, cost, readiness, history)
    historical_path = root / "research/v2/evidence/scientific-run-1/checkpoint.json"
    historical_raw = historical_path.read_bytes()
    _expect_hash(
        historical_raw,
        "e689877a0d2dc6cdc4b0022840e39e20b579f8301b8282acb16825a561aa0dd1",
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
        completed_ordinals=(1, 3),
        attrition_ordinals=(2,),
        provider_request_attempts=3,
        accepted_provider_calls=2,
        infrastructure_failures=1,
        observed_cost_usd=Decimal("0.1111875"),
        historical_unknown_cost_reserve_usd=Decimal("0.1175"),
    )
    ordinal_three = ExecutionResult(
        ExecutionIdentity(3, "PySnooper-2", "GRAPH_CONSTRAINTS"),
        ExecutionStatus.COMPLETE,
        1,
        15184,
        2000,
        Decimal("0.06796"),
        Decimal("0"),
        StageStatus.NOT_RUN,
        StageStatus.NOT_RUN,
        StageStatus.NOT_RUN,
        StageStatus.NOT_RUN,
        TerminalClassification.INCOMPLETE_RESPONSE,
        ("d52bafa51eb1f4c107b1ddc46f110e93aeb263811b43e09f36140088da20e450",),
        ProviderResponseState.INCOMPLETE_MAX_OUTPUT,
    )
    base = load_frozen_protocol(root)
    return ContinuationState(
        replace(
            base,
            fingerprint=TERMINAL_CONTINUATION_PROTOCOL,
            readiness_fingerprint=TERMINAL_READINESS,
        ),
        ledger,
        (*results, ordinal_three),
        failures,
    )


def _validate_terminal_artifacts(
    protocol: dict[str, object],
    carried: dict[str, object],
    cost: dict[str, object],
    readiness: dict[str, object],
    history: dict[str, object],
) -> None:
    if not (
        protocol.get("fingerprint") == TERMINAL_CONTINUATION_PROTOCOL
        and protocol.get("prior_protocol_fingerprint") == TERMINAL_PRIOR_PROTOCOL
        and protocol.get("authorization_token") == TERMINAL_AUTHORIZATION
        and protocol.get("next_ordinal") == 4
        and protocol.get("maximum_new_provider_requests") == 5
        and protocol.get("maximum_output_tokens") == 2000
        and protocol.get("reasoning_effort") == "medium"
        and protocol.get("retries") == 0
        and protocol.get("parallel_calls") is False
    ):
        raise ValueError("terminal continuation protocol mismatch")
    if not (
        carried.get("fingerprint") == TERMINAL_CARRIED_CHECKPOINT
        and carried.get("completed_ordinals") == [1, 3]
        and carried.get("attrition_ordinals") == [2]
        and carried.get("next_ordinal") == 4
        and carried.get("provider_request_attempts") == 3
        and carried.get("reliably_accepted_provider_calls") == 2
        and carried.get("completed_scientific_executions") == 2
        and carried.get("observed_cost_usd") == "0.1111875"
    ):
        raise ValueError("terminal carried checkpoint mismatch")
    if not (
        cost.get("fingerprint") == TERMINAL_COST_ADMISSION
        and cost.get("historical_observed_cost_usd") == "0.1111875"
        and cost.get("historical_unknown_cost_reserve_usd") == "0.1175"
        and cost.get("future_reservation_usd") == "0.5875"
        and cost.get("conservative_total_maximum_usd") == "0.8161875"
        and cost.get("absolute_ceiling_usd") == "1.0000"
    ):
        raise ValueError("terminal continuation cost admission mismatch")
    if not (
        readiness.get("fingerprint") == TERMINAL_READINESS
        and readiness.get("V2_ORDINALS_4_TO_8_CONTINUATION_READY") is True
        and readiness.get("remaining_ordinals") == list(TERMINAL_REMAINING_ORDINALS)
        and readiness.get("provider_calls_executed") == 0
        and readiness.get("scientific_executions") == 0
    ):
        raise ValueError("terminal continuation readiness mismatch")
    if not (
        history.get("fingerprint") == TERMINAL_HISTORY
        and history.get("source_archive_sha256") == SOURCE_ARCHIVE_SHA256
        and history.get("preflight_archive_sha256") == PREFLIGHT_ARCHIVE_SHA256
        and history.get("inner_evidence_zip_sha256") == INNER_ARCHIVE_SHA256
        and history.get("protocol_fingerprint") == TERMINAL_PRIOR_PROTOCOL
    ):
        raise ValueError("terminal historical evidence mismatch")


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
