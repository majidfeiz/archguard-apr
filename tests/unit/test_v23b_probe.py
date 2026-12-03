import json
import shutil
from decimal import Decimal
from pathlib import Path

import pytest
from typer.testing import CliRunner

from archguard.domain.canonical import canonical_json
from archguard.entrypoints.cli.app import app
from archguard.infrastructure.v23b_probe import (
    AUTHORIZATION,
    BLOCKER,
    HARD_CEILING_USD,
    MAX_COST_USD,
    authorize_live,
    check_only,
    worst_case_cost,
)

pytestmark = pytest.mark.unit


def test_check_only_is_bound_provider_free_and_deterministic(repository_root: Path) -> None:
    first = check_only(repository_root)
    second = check_only(repository_root)
    assert first == second
    assert first.provider_request_attempts == first.scientific_executions == 0
    assert first.live_enabled is False and first.blockers == (BLOCKER,)
    result = CliRunner().invoke(
        app,
        ["v2-micro-pilot", "capability-probe-check-only", "--root", str(repository_root)],
    )
    assert result.exit_code == 0
    assert json.loads(result.output)["provider_request_attempts"] == 0


def test_authorization_and_duplicate_prevention_fail_closed() -> None:
    with pytest.raises(ValueError, match="exact future human authorization"):
        authorize_live("wrong")
    with pytest.raises(ValueError, match=BLOCKER):
        authorize_live(AUTHORIZATION)


def test_one_call_and_budget_limits_are_exact(repository_root: Path, tmp_path: Path) -> None:
    assert worst_case_cost() == MAX_COST_USD == Decimal("0.06644")
    assert MAX_COST_USD < HARD_CEILING_USD == Decimal("0.0670")
    root = tmp_path / "root"
    shutil.copytree(repository_root / "research", root / "research")
    path = root / "research/v2.3b/proposal/capability-probe.json"
    value = json.loads(path.read_bytes())
    value["maximum_requests"] = 2
    unsigned = {key: item for key, item in value.items() if key != "fingerprint"}
    value["fingerprint"] = __import__("hashlib").sha256(canonical_json(unsigned)).hexdigest()
    path.write_bytes(canonical_json(value))
    with pytest.raises(ValueError, match="proposal mismatch"):
        check_only(root)


def test_success_criteria_reject_non_capability_outcomes(repository_root: Path) -> None:
    criteria = json.loads(
        (repository_root / "research/v2.3b/proposal/success-criteria.json").read_bytes()
    )
    assert criteria["all_required"] is True
    assert criteria["checks"] == [
        "STRICT_SCHEMA_ACCEPTED",
        "NONEMPTY_STRUCTURED_PATCH_EXTRACTED",
        "PATCH_POLICY_PASSED",
        "PATCH_APPLIED",
        "EVALUATOR_PASSED",
    ]
    assert set(criteria["non_success_outcomes"]) == {
        "SCHEMA_VALID_NO_PATCH",
        "INCOMPLETE_RESPONSE",
        "PROVIDER_REFUSAL",
    }


def test_v22_and_v23a_frozen_bindings_unchanged(repository_root: Path) -> None:
    final = json.loads(
        (repository_root / "research/v2/results/final/final-manifest.json").read_bytes()
    )
    assert (
        final["fingerprint"] == "d9916c45acaad94a57ac0257890ce3d22596d46e78a367ad4c9c66b4e2b80095"
    )
    readiness = json.loads(
        (repository_root / "research/v2.3/readiness/patch-reliability-readiness.json").read_bytes()
    )
    assert (
        readiness["fingerprint"]
        == "8fdd14c8e821b6f489de1a1a2d0eb501479ef8604b7c31bfa52a9687d20fb943"
    )
