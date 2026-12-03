"""Offline-only V2.3B capability-probe proposal validation."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import cast

from archguard.domain.canonical import canonical_json
from archguard.infrastructure.json_codec import unique_object
from archguard.infrastructure.v23_replay import contract_fingerprint, validate_contract

MODEL = "gpt-5.4-2026-03-05"
REASONING = "low"
MAX_INPUT_TOKENS = 2_000
MAX_OUTPUT_TOKENS = 4_096
INPUT_PER_MILLION = Decimal("2.50")
OUTPUT_PER_MILLION = Decimal("15.00")
MAX_COST_USD = Decimal("0.06644")
HARD_CEILING_USD = Decimal("0.0670")
MAX_REQUESTS = 1
AUTHORIZATION = "AUTHORIZE_V2_3B_PATCH_CAPABILITY_PROBE_1_CALL"
BLOCKER = "DURABLE_SINGLE_USE_AUTHORIZATION_NOT_IMPLEMENTED"
V23A_CONTRACT = "dcab88924310905b0430354efc9341a8466bb4e3898ecf0800fc4558946da6d7"
V23A_READINESS = "8fdd14c8e821b6f489de1a1a2d0eb501479ef8604b7c31bfa52a9687d20fb943"


@dataclass(frozen=True)
class CheckOnlyResult:
    status: str
    proposal_fingerprint: str
    live_enabled: bool
    blockers: tuple[str, ...]
    provider_request_attempts: int = 0
    scientific_executions: int = 0


def worst_case_cost() -> Decimal:
    return (
        Decimal(MAX_INPUT_TOKENS) * INPUT_PER_MILLION
        + Decimal(MAX_OUTPUT_TOKENS) * OUTPUT_PER_MILLION
    ) / Decimal(1_000_000)


def check_only(root: Path) -> CheckOnlyResult:
    root = root.resolve()
    validate_contract()
    if contract_fingerprint() != V23A_CONTRACT:
        raise ValueError("V2.3A contract fingerprint mismatch")
    readiness = _canonical(root / "research/v2.3/readiness/patch-reliability-readiness.json")
    if readiness.get("fingerprint") != V23A_READINESS:
        raise ValueError("V2.3A readiness fingerprint mismatch")
    proposal = _canonical(root / "research/v2.3b/proposal/capability-probe.json")
    _validate_proposal(proposal)
    return CheckOnlyResult(
        "CHECK_ONLY_VALID_LIVE_DISABLED",
        str(proposal["fingerprint"]),
        False,
        (BLOCKER,),
    )


def authorize_live(authorization: str) -> None:
    if authorization != AUTHORIZATION:
        raise ValueError("exact future human authorization is required")
    raise ValueError(BLOCKER)


def _validate_proposal(value: dict[str, object]) -> None:
    if not (
        value.get("model") == MODEL
        and value.get("reasoning_effort") == REASONING
        and value.get("max_input_tokens") == MAX_INPUT_TOKENS
        and value.get("max_output_tokens") == MAX_OUTPUT_TOKENS
        and value.get("maximum_requests") == 1
        and value.get("sdk_retries") == 0
        and value.get("tools") == []
        and value.get("maximum_cost_usd") == format(MAX_COST_USD, "f")
        and value.get("hard_ceiling_usd") == format(HARD_CEILING_USD, "f")
        and value.get("live_execution_enabled") is False
        and value.get("blocker_codes") == [BLOCKER]
    ):
        raise ValueError("capability-probe proposal mismatch")
    if worst_case_cost() != MAX_COST_USD or worst_case_cost() > HARD_CEILING_USD:
        raise ValueError("capability-probe budget mismatch")


def _canonical(path: Path) -> dict[str, object]:
    raw = path.read_bytes()
    value = json.loads(raw, object_pairs_hook=unique_object)
    if not isinstance(value, dict) or canonical_json(value) != raw:
        raise ValueError("proposal artifact must be canonical JSON")
    unsigned = {key: item for key, item in value.items() if key != "fingerprint"}
    expected = hashlib.sha256(canonical_json(unsigned)).hexdigest()
    if value.get("fingerprint") != expected:
        raise ValueError("proposal fingerprint mismatch")
    return cast(dict[str, object], value)
