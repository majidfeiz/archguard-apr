"""Generate canonical offline V2.3B capability-probe proposal artifacts."""

from __future__ import annotations

import hashlib
from pathlib import Path

from archguard.domain.canonical import canonical_json
from archguard.infrastructure.v23b_probe import (
    AUTHORIZATION,
    BLOCKER,
    HARD_CEILING_USD,
    MAX_COST_USD,
    MAX_INPUT_TOKENS,
    MAX_OUTPUT_TOKENS,
    MODEL,
    REASONING,
    V23A_CONTRACT,
    V23A_READINESS,
)


def signed(value: dict[str, object]) -> dict[str, object]:
    value["fingerprint"] = hashlib.sha256(canonical_json(value)).hexdigest()
    return value


def build(root: Path) -> None:
    output = root / "research/v2.3b/proposal"
    output.mkdir(parents=True, exist_ok=True)
    task = signed(
        {
            "schema": "archguard.v2.3b-synthetic-task/v1",
            "task_id": "replace-synthetic-status-literal",
            "input_document": "status=old\n",
            "required_behavior": "replace old with ready in value.txt",
            "expected_changed_paths": ["value.txt"],
            "contains_benchmark_source": False,
            "contains_gold_patch": False,
            "tools_allowed": False,
        }
    )
    criteria = signed(
        {
            "schema": "archguard.v2.3b-success-criteria/v1",
            "all_required": True,
            "checks": [
                "STRICT_SCHEMA_ACCEPTED",
                "NONEMPTY_STRUCTURED_PATCH_EXTRACTED",
                "PATCH_POLICY_PASSED",
                "PATCH_APPLIED",
                "EVALUATOR_PASSED",
            ],
            "non_success_outcomes": [
                "SCHEMA_VALID_NO_PATCH",
                "INCOMPLETE_RESPONSE",
                "PROVIDER_REFUSAL",
            ],
            "usage_and_cost_reported_separately": True,
        }
    )
    pricing = signed(
        {
            "schema": "archguard.v2.3b-pricing/v1",
            "verified_date": "2026-12-03",
            "source": "https://developers.openai.com/api/docs/pricing",
            "model_source": "https://developers.openai.com/api/docs/models/gpt-5.4",
            "reasoning_source": "https://developers.openai.com/api/docs/guides/reasoning",
            "input_per_million_usd": "2.50",
            "output_per_million_usd": "15.00",
            "reasoning_billed_within_output_bound": True,
            "bounded_input_tokens": MAX_INPUT_TOKENS,
            "bounded_output_tokens": MAX_OUTPUT_TOKENS,
            "worst_case_cost_usd": format(MAX_COST_USD, "f"),
        }
    )
    proposal = signed(
        {
            "schema": "archguard.v2.3b-capability-probe-proposal/v1",
            "v2_3a_contract_fingerprint": V23A_CONTRACT,
            "v2_3a_readiness_fingerprint": V23A_READINESS,
            "response_contract": "archguard.patch-response/v2.3",
            "model": MODEL,
            "reasoning_effort": REASONING,
            "max_input_tokens": MAX_INPUT_TOKENS,
            "max_output_tokens": MAX_OUTPUT_TOKENS,
            "maximum_requests": 1,
            "sdk_retries": 0,
            "tools": [],
            "maximum_cost_usd": format(MAX_COST_USD, "f"),
            "hard_ceiling_usd": format(HARD_CEILING_USD, "f"),
            "authorization_token": AUTHORIZATION,
            "authorization_consumption": "DURABLE_SINGLE_USE_REQUIRED",
            "live_execution_enabled": False,
            "blocker_codes": [BLOCKER],
            "synthetic_task_fingerprint": task["fingerprint"],
            "success_criteria_fingerprint": criteria["fingerprint"],
            "pricing_fingerprint": pricing["fingerprint"],
            "provider_request_attempts": 0,
            "scientific_executions": 0,
        }
    )
    readiness = signed(
        {
            "schema": "archguard.v2.3b-probe-readiness/v1",
            "status": "CHECK_ONLY_READY_LIVE_BLOCKED",
            "proposal_fingerprint": proposal["fingerprint"],
            "check_only_available": True,
            "credentials_required_for_check_only": False,
            "outbound_requests_in_check_only": 0,
            "live_execution_enabled": False,
            "blocker_codes": [BLOCKER],
        }
    )
    for name, value in {
        "synthetic-task.json": task,
        "success-criteria.json": criteria,
        "pricing.json": pricing,
        "capability-probe.json": proposal,
        "readiness.json": readiness,
    }.items():
        (output / name).write_bytes(canonical_json(value))


if __name__ == "__main__":
    build(Path(__file__).resolve().parents[1])
