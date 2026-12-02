import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from archguard.entrypoints.cli.app import app
from archguard.infrastructure.v23_replay import contract_fingerprint, replay, validate_contract

pytestmark = pytest.mark.unit


def run_fixture(root: Path, tmp: Path, name: str):  # type: ignore[no-untyped-def]
    workspace = tmp / name
    workspace.mkdir()
    (workspace / "value.txt").write_text("old\n")
    output = tmp / f"{name}.result.json"
    result = replay(root / f"research/v2.3/fixtures/{name}.json", workspace, output)
    return result, workspace, output


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("valid-structured", "SUCCESSFUL_REPAIR"),
        ("tests-fail", "TEST_FAILURE"),
        ("architecture-fail", "ARCHITECTURE_VIOLATION"),
        ("incomplete-max-output", "RESPONSE_INCOMPLETE"),
        ("refusal", "PROVIDER_REFUSAL"),
        ("invalid-diff", "PATCH_SYNTAX_INVALID"),
        ("path-traversal", "PATCH_POLICY_REJECTED"),
    ],
)
def test_replay_exact_stages(
    repository_root: Path, tmp_path: Path, name: str, expected: str
) -> None:
    result, workspace, output = run_fixture(repository_root, tmp_path, name)
    assert result.classification == expected
    assert b"--- a/" not in output.read_bytes() and b"old" not in output.read_bytes()
    if expected in {
        "RESPONSE_INCOMPLETE",
        "PROVIDER_REFUSAL",
        "PATCH_SYNTAX_INVALID",
        "PATCH_POLICY_REJECTED",
    }:
        assert (workspace / "value.txt").read_text() == "old\n"


def test_replay_is_deterministic_and_cli_provider_free(
    repository_root: Path, tmp_path: Path
) -> None:
    (tmp_path / "one").mkdir()
    (tmp_path / "two").mkdir()
    first, _, a = run_fixture(repository_root, tmp_path / "one", "architecture-pass")
    second, _, b = run_fixture(repository_root, tmp_path / "two", "architecture-pass")
    assert a.read_bytes() == b.read_bytes()
    assert first.reached_architecture and second.reached_evaluator
    workspace = tmp_path / "cli"
    workspace.mkdir()
    (workspace / "value.txt").write_text("old\n")
    result = CliRunner().invoke(
        app,
        [
            "v2-micro-pilot",
            "patch-replay",
            "--fixture",
            str(repository_root / "research/v2.3/fixtures/valid-structured.json"),
            "--workspace",
            str(workspace),
            "--output",
            str(tmp_path / "cli.json"),
        ],
    )
    assert result.exit_code == 0 and "SUCCESSFUL_REPAIR" in result.output


def test_readiness_contract_and_frozen_v22(repository_root: Path) -> None:
    validate_contract()
    assert len(contract_fingerprint()) == 64
    readiness = json.loads(
        (repository_root / "research/v2.3/readiness/patch-reliability-readiness.json").read_bytes()
    )
    assert readiness["V2_3_PATCH_RELIABILITY_READY"] is True and readiness["fixture_count"] == 31
    manifest = json.loads(
        (repository_root / "research/v2/results/final/final-manifest.json").read_bytes()
    )
    assert (
        manifest["fingerprint"]
        == "d9916c45acaad94a57ac0257890ce3d22596d46e78a367ad4c9c66b4e2b80095"
    )


def test_every_registered_fixture_matches_expected_classification(
    repository_root: Path, tmp_path: Path
) -> None:
    registry = json.loads(
        (repository_root / "research/v2.3/readiness/fixture-registry.json").read_bytes()
    )["fixtures"]
    for item in registry:
        fixture_root = tmp_path / item["fixture_id"]
        fixture_root.mkdir()
        result, _, _ = run_fixture(repository_root, fixture_root, item["fixture_id"])
        assert result.classification == item["expected_classification"]
