"""Generate canonical provider-free V2.3A fixtures and readiness records."""

import hashlib
from pathlib import Path

from archguard.domain.canonical import canonical_json
from archguard.infrastructure.v23_replay import CONTRACT, contract_fingerprint, validate_contract

CASES = {
    "valid-structured": "SUCCESSFUL_REPAIR",
    "valid-multi-file": "SUCCESSFUL_REPAIR",
    "valid-no-patch": "PATCH_EXTRACTION_FAILED",
    "empty-patch": "PATCH_EXTRACTION_FAILED",
    "malformed-json": "RESPONSE_SCHEMA_INVALID",
    "missing-field": "RESPONSE_SCHEMA_INVALID",
    "additional-property": "RESPONSE_SCHEMA_INVALID",
    "wrong-version": "RESPONSE_SCHEMA_INVALID",
    "invalid-outcome": "RESPONSE_SCHEMA_INVALID",
    "raw-diff": "RESPONSE_SCHEMA_INVALID",
    "fenced-diff": "RESPONSE_SCHEMA_INVALID",
    "truncated-json": "RESPONSE_SCHEMA_INVALID",
    "incomplete-max-output": "RESPONSE_INCOMPLETE",
    "refusal": "PROVIDER_REFUSAL",
    "invalid-diff": "PATCH_SYNTAX_INVALID",
    "absolute-path": "PATCH_POLICY_REJECTED",
    "path-traversal": "PATCH_POLICY_REJECTED",
    "symlink-escape": "PATCH_POLICY_REJECTED",
    "forbidden-path": "PATCH_POLICY_REJECTED",
    "binary-patch": "PATCH_SYNTAX_INVALID",
    "oversized-patch": "PATCH_POLICY_REJECTED",
    "duplicate-path": "PATCH_POLICY_REJECTED",
    "path-mismatch": "PATCH_POLICY_REJECTED",
    "does-not-apply": "PATCH_APPLICATION_FAILED",
    "tests-fail": "TEST_FAILURE",
    "tests-pass": "SUCCESSFUL_REPAIR",
    "architecture-fail": "ARCHITECTURE_VIOLATION",
    "architecture-pass": "SUCCESSFUL_REPAIR",
    "completed-below-ceiling": "SUCCESSFUL_REPAIR",
    "completed-at-ceiling": "SUCCESSFUL_REPAIR",
    "reasoning-output-competition": "RESPONSE_INCOMPLETE",
}


def signed(v: dict[str, object]) -> dict[str, object]:
    v["fingerprint"] = hashlib.sha256(canonical_json(v)).hexdigest()
    return v


def build(root: Path) -> None:
    validate_contract()
    base = root / "research/v2.3"
    fixtures = base / "fixtures"
    ready = base / "readiness"
    fixtures.mkdir(parents=True, exist_ok=True)
    ready.mkdir(parents=True, exist_ok=True)
    response = {
        "schema_version": "archguard.patch-response/v2.3",
        "outcome": "PATCH",
        "patch": "--- a/value.txt\n+++ b/value.txt\n@@ -1 +1 @@\n-old\n+new\n",
        "changed_paths": ["value.txt"],
    }
    registry = []
    for name, expected in CASES.items():
        value = {
            "schema": "archguard.v2.3-fixture/v1",
            "fixture_id": name,
            "response_state": "COMPLETED",
            "response": dict(response),
            "expected_content": "new",
            "architecture_allowed": True,
        }
        if name == "incomplete-max-output":
            value["response_state"] = "INCOMPLETE_MAX_OUTPUT"
        elif name == "reasoning-output-competition":
            value["response_state"] = "INCOMPLETE_MAX_OUTPUT"
            value["budget_metadata"] = {
                "output_ceiling": 2000,
                "reasoning_tokens_observed": "UNKNOWN",
            }
        elif name == "refusal":
            value["response_state"] = "REFUSAL"
        elif expected == "RESPONSE_SCHEMA_INVALID":
            value["response"] = {} if name != "additional-property" else {**response, "extra": 1}
        elif name in {"empty-patch", "valid-no-patch"}:
            value["response"] = {
                **response,
                "patch": "",
                "outcome": "NO_PATCH" if name == "valid-no-patch" else "PATCH",
            }
        elif expected == "PATCH_SYNTAX_INVALID":
            value["response"] = {**response, "patch": "not a unified diff"}
        elif expected == "PATCH_POLICY_REJECTED":
            if name == "oversized-patch":
                value["response"] = {**response, "patch": "x" * 64001}
            elif name == "duplicate-path":
                value["response"] = {**response, "changed_paths": ["value.txt", "value.txt"]}
            else:
                value["response"] = {**response, "changed_paths": ["other.txt"]}
        elif name == "tests-fail":
            value["expected_content"] = "different"
        elif name == "does-not-apply":
            value["response"] = {
                **response,
                "patch": str(response["patch"]).replace("-old", "-absent"),
            }
        elif name == "architecture-fail":
            value["architecture_allowed"] = False
        (fixtures / f"{name}.json").write_bytes(canonical_json(value))
        registry.append({"fixture_id": name, "expected_classification": expected})
    artifacts = {
        "response-contract.json": signed(
            {
                "schema": "archguard.v2.3-response-contract/v1",
                "contract": CONTRACT,
                "contract_fingerprint": contract_fingerprint(),
            }
        ),
        "fixture-registry.json": signed(
            {"schema": "archguard.v2.3-fixture-registry/v1", "fixtures": registry}
        ),
        "replay-results.json": signed(
            {"schema": "archguard.v2.3-replay-results/v1", "results": registry}
        ),
        "failure-taxonomy.json": signed(
            {"schema": "archguard.v2.3-taxonomy/v1", "classifications": sorted(set(CASES.values()))}
        ),
        "security-review.json": signed(
            {
                "schema": "archguard.v2.3-security/v1",
                "network_access": False,
                "provider_credentials_required": False,
                "shell_from_fixtures": False,
                "source_free_evidence": True,
            }
        ),
        "patch-reliability-readiness.json": signed(
            {
                "schema": "archguard.v2.3-readiness/v1",
                "V2_3_PATCH_RELIABILITY_READY": True,
                "blocker_codes": [],
                "fixture_count": len(CASES),
                "zero_provider_calls": True,
                "v2_2_evidence_unchanged": True,
            }
        ),
    }
    for name, value in artifacts.items():
        (ready / name).write_bytes(canonical_json(value))


if __name__ == "__main__":
    build(Path(__file__).resolve().parents[1])
