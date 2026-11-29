import hashlib
import json
import shutil
import zipfile
from decimal import Decimal
from pathlib import Path

import pytest
from typer.testing import CliRunner

from archguard.application.services.v2_execution import V2MicroPilotRunner
from archguard.domain.canonical import canonical_json
from archguard.domain.v2_execution import BudgetLedger
from archguard.entrypoints.cli.app import app
from archguard.infrastructure.v2_continuation import (
    AUTHORIZATION,
    CONTINUATION_PROTOCOL,
    CONTINUATION_READINESS,
    REMAINING_ORDER,
    REMAINING_ORDINALS,
    load_continuation,
    validate_check_only_artifact,
)
from archguard.infrastructure.v2_evidence import AtomicCheckpointStore, load_checkpoint
from archguard.infrastructure.v2_runtime import (
    DeterministicFakeProvider,
    FakePreparer,
    FakeProcessor,
    NoopCleanup,
)

pytestmark = pytest.mark.unit


def test_continuation_artifacts_are_canonical_and_exact(repository_root: Path) -> None:
    state = load_continuation(repository_root)
    assert state.protocol.fingerprint == CONTINUATION_PROTOCOL
    assert state.protocol.readiness_fingerprint == CONTINUATION_READINESS
    assert state.ledger.completed_ordinals == (1,)
    assert state.ledger.attrition_ordinals == (2,)
    assert state.ledger.next_ordinal == 3
    assert state.ledger.provider_request_attempts == 2
    assert state.ledger.accepted_provider_calls == state.ledger.completed_calls == 1
    assert state.ledger.observed_cost_usd == Decimal("0.0432275")
    assert state.ledger.historical_unknown_cost_reserve_usd == Decimal("0.1175")
    assert tuple(item.identity.ordinal for item in state.results) == (1,)
    assert tuple(item.identity.ordinal for item in state.failures) == (2,)
    assert AUTHORIZATION == "AUTHORIZE_V2_CONTINUATION_ORDINALS_3_TO_8_USD_1"
    assert REMAINING_ORDINALS == (3, 4, 5, 6, 7, 8)
    assert REMAINING_ORDER[0] == "PySnooper-2:GRAPH_CONSTRAINTS"

    for relative in (
        "research/v2/evidence/check-only-run-46158855114.json",
        "research/v2/protocol/ordinals-3-8-continuation.json",
        "research/v2/checkpoints/ordinals-3-8-carried.json",
        "research/v2/readiness/ordinals-3-8-cost-admission.json",
        "research/v2/readiness/ordinals-3-8-continuation-readiness.json",
    ):
        value = json.loads((repository_root / relative).read_bytes())
        fingerprint = value.pop("fingerprint")
        assert fingerprint == hashlib.sha256(canonical_json(value)).hexdigest()


def test_only_ordinals_three_through_eight_execute_and_never_repeat(
    repository_root: Path, tmp_path: Path
) -> None:
    state = load_continuation(repository_root)
    provider = DeterministicFakeProvider()
    runner = V2MicroPilotRunner(
        FakePreparer(state.protocol.fairness_fingerprint),
        provider,
        FakeProcessor(),
        AtomicCheckpointStore(tmp_path / "checkpoint.json", carried_calls=2),
        NoopCleanup(),
    )
    ledger, results, failures, cleaned = runner.run(state.ledger, state.results, state.failures)
    assert cleaned
    assert tuple(item.ordinal for item in provider.calls) == REMAINING_ORDINALS
    assert ledger.completed_ordinals == (1, 3, 4, 5, 6, 7, 8)
    assert ledger.attrition_ordinals == (2,)
    assert ledger.provider_request_attempts == 8
    assert ledger.accepted_provider_calls == 7
    assert ledger.completed_calls == 7
    assert ledger.remaining_provider_requests == 0
    assert len(results) == 7 and tuple(item.identity.ordinal for item in failures) == (2,)
    assert ledger.historical_unknown_cost_reserve_usd == Decimal("0.1175")
    assert ledger.observed_cost_usd > Decimal("0.0432275")
    assert ledger.observed_cost_usd + ledger.historical_unknown_cost_reserve_usd < Decimal("1")
    with pytest.raises(ValueError, match="provider call ceiling"):
        ledger.reserve(9)

    resumed_provider = DeterministicFakeProvider()
    resumed = V2MicroPilotRunner(
        FakePreparer(state.protocol.fairness_fingerprint),
        resumed_provider,
        FakeProcessor(),
        AtomicCheckpointStore(tmp_path / "resumed.json", carried_calls=8),
        NoopCleanup(),
    )
    resumed.run(ledger, results, failures)
    assert resumed_provider.calls == []


def test_ordinals_one_and_two_and_contradictory_states_fail_closed() -> None:
    carried = BudgetLedger(
        completed_ordinals=(1,),
        attrition_ordinals=(2,),
        provider_request_attempts=2,
        accepted_provider_calls=1,
        infrastructure_failures=1,
        observed_cost_usd=Decimal("0.0432275"),
        historical_unknown_cost_reserve_usd=Decimal("0.1175"),
    )
    for ordinal in (1, 2, 4):
        with pytest.raises(ValueError, match="out-of-order or duplicate"):
            carried.reserve(ordinal)
    assert carried.reserve(3).in_flight_ordinal == 3
    with pytest.raises(ValueError, match="contradictory resume state"):
        BudgetLedger(
            completed_ordinals=(1,),
            attrition_ordinals=(3,),
            provider_request_attempts=2,
            accepted_provider_calls=1,
            infrastructure_failures=1,
            historical_unknown_cost_reserve_usd=Decimal("0.1175"),
        )
    with pytest.raises(ValueError, match="unknown-cost reserve"):
        BudgetLedger(
            completed_ordinals=(1,),
            attrition_ordinals=(2,),
            provider_request_attempts=2,
            accepted_provider_calls=1,
            infrastructure_failures=1,
        )


def test_cost_admission_keeps_observed_and_unknown_separate(repository_root: Path) -> None:
    path = repository_root / "research/v2/readiness/ordinals-3-8-cost-admission.json"
    value = json.loads(path.read_bytes())
    observed = Decimal(value["historical_observed_cost_usd"])
    unknown = Decimal(value["historical_unknown_cost_reserve_usd"])
    future = Decimal(value["future_reservation_usd"])
    total = Decimal(value["conservative_total_maximum_usd"])
    assert (observed, unknown, future) == (
        Decimal("0.0432275"),
        Decimal("0.1175"),
        Decimal("0.7050"),
    )
    assert observed + unknown + future == total == Decimal("0.8657275")
    assert total < Decimal(value["absolute_ceiling_usd"])


def test_tampered_carried_checkpoint_and_resume_fail_closed(
    repository_root: Path, tmp_path: Path
) -> None:
    root = tmp_path / "repository"
    shutil.copytree(repository_root / "research", root / "research")
    path = root / "research/v2/checkpoints/ordinals-3-8-carried.json"
    value = json.loads(path.read_bytes())
    value["next_ordinal"] = 2
    path.write_bytes(canonical_json(value))
    with pytest.raises(ValueError, match="fingerprint mismatch"):
        load_continuation(root)

    state = load_continuation(repository_root)
    checkpoint = tmp_path / "checkpoint.json"
    AtomicCheckpointStore(checkpoint, carried_calls=2).write(
        state.ledger, state.results, state.failures
    )
    raw = json.loads(checkpoint.read_bytes())
    raw["ledger"]["attrition_ordinals"] = []
    checkpoint.write_bytes(canonical_json(raw))
    with pytest.raises(ValueError, match="fingerprint mismatch"):
        load_checkpoint(checkpoint)


def test_check_only_artifact_and_cli_are_provider_free(
    repository_root: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    member = (
        repository_root / "research/v2/readiness/amended-micro-pilot-readiness.json"
    ).read_bytes()
    archive_path = tmp_path / "preflight.zip"
    with zipfile.ZipFile(archive_path, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("amended-micro-pilot-readiness.json", member)
    monkeypatch.setattr(
        "archguard.infrastructure.v2_continuation.CHECK_ONLY_ZIP_SHA256",
        hashlib.sha256(archive_path.read_bytes()).hexdigest(),
    )
    assert validate_check_only_artifact(archive_path) == member
    monkeypatch.undo()
    result = CliRunner().invoke(
        app,
        ["v2-micro-pilot", "continuation-validate", "--root", str(repository_root)],
    )
    assert result.exit_code == 0
    assert json.loads(result.output) == {
        "first_ordinal": 3,
        "fingerprint": CONTINUATION_PROTOCOL,
        "status": "VALID",
    }


def test_check_only_archive_attacks_fail_closed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "bad.zip"
    path.write_bytes(b"not a zip")
    with pytest.raises(ValueError, match="hash mismatch"):
        validate_check_only_artifact(path)
    monkeypatch.setattr(
        "archguard.infrastructure.v2_continuation.CHECK_ONLY_ZIP_SHA256",
        hashlib.sha256(path.read_bytes()).hexdigest(),
    )
    with pytest.raises(ValueError, match="invalid check-only"):
        validate_check_only_artifact(path)

    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("wrong.json", b"{}\n")
    monkeypatch.setattr(
        "archguard.infrastructure.v2_continuation.CHECK_ONLY_ZIP_SHA256",
        hashlib.sha256(path.read_bytes()).hexdigest(),
    )
    with pytest.raises(ValueError, match="membership mismatch"):
        validate_check_only_artifact(path)


@pytest.mark.parametrize(
    ("relative", "field", "value", "message"),
    [
        (
            "research/v2/protocol/ordinals-3-8-continuation.json",
            "maximum_new_provider_requests",
            7,
            "continuation protocol mismatch",
        ),
        (
            "research/v2/checkpoints/ordinals-3-8-carried.json",
            "next_ordinal",
            2,
            "carried continuation checkpoint mismatch",
        ),
        (
            "research/v2/readiness/ordinals-3-8-cost-admission.json",
            "future_reservation_usd",
            "0.8000",
            "continuation cost admission mismatch",
        ),
        (
            "research/v2/readiness/ordinals-3-8-continuation-readiness.json",
            "maximum_new_provider_requests",
            7,
            "continuation readiness mismatch",
        ),
        (
            "research/v2/evidence/check-only-run-46158855114.json",
            "provider_calls",
            1,
            "check-only evidence mismatch",
        ),
    ],
)
def test_semantically_contradictory_artifacts_fail_closed(
    repository_root: Path,
    tmp_path: Path,
    relative: str,
    field: str,
    value: object,
    message: str,
) -> None:
    root = tmp_path / field
    shutil.copytree(repository_root / "research", root / "research")
    path = root / relative
    document = json.loads(path.read_bytes())
    document[field] = value
    unsigned = {key: item for key, item in document.items() if key != "fingerprint"}
    document["fingerprint"] = hashlib.sha256(canonical_json(unsigned)).hexdigest()
    path.write_bytes(canonical_json(document))
    with pytest.raises(ValueError, match=message):
        load_continuation(root)
