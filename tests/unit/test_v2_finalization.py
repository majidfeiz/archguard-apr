import csv
import hashlib
import importlib.util
import json
from io import StringIO
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit


def _builder(root: Path):  # type: ignore[no-untyped-def]
    path = root / "scripts/finalize_v2.py"
    spec = importlib.util.spec_from_file_location("finalize_v2", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.build(root)


def test_final_artifacts_are_deterministic_and_exact(repository_root: Path) -> None:
    first = _builder(repository_root)
    assert first == _builder(repository_root)
    output = repository_root / "research/v2/results/final"
    assert {path.name: path.read_bytes() for path in output.iterdir()} == first
    manifest = json.loads(first["final-manifest.json"])
    assert manifest["V2_MICRO_PILOT_STATUS"] == "COMPLETED_WITH_ATTRITION"
    assert manifest["completed_ordinals"] == [1, 3, 4, 5, 6, 7, 8]
    assert manifest["attrition_ordinals"] == [2]
    assert manifest["provider_request_attempts"] == 8


def test_final_aggregates_costs_tokens_and_no_overclaim(repository_root: Path) -> None:
    artifacts = _builder(repository_root)
    costs = json.loads(artifacts["token-cost-report.json"])
    assert (costs["input_tokens"], costs["output_tokens"]) == (76121, 9186)
    assert costs["observed_cost_usd"] == "0.3280925"
    assert costs["historical_unknown_cost_reserve_usd"] == "0.1175"
    conditions = {
        item["condition"]: item
        for item in json.loads(artifacts["condition-summary.json"])["conditions"]
    }
    assert conditions["BASELINE"]["known_observed_cost_usd"] == "0.0644975"
    assert conditions["GRAPH_ONLY"]["attrition"] == 1
    assert conditions["GRAPH_CONSTRAINTS"]["input_tokens"] == 27762
    assert conditions["FULL_ARCHGUARD"]["known_observed_cost_usd"] == "0.1106100"
    descriptive = json.loads(artifacts["descriptive-results.json"])
    assert descriptive["study_type"] == "EXPLORATORY_ENGINEERING_MICRO_PILOT"
    assert "no superiority or generalization claim is supported" in descriptive["claims"]
    assert (
        json.loads(artifacts["threats-to-validity.json"])[
            "inferential_significance_testing_performed"
        ]
        is False
    )
    assert len(list(csv.DictReader(StringIO(artifacts["execution-table.csv"].decode())))) == 8


def test_imported_members_match_frozen_checksums(repository_root: Path) -> None:
    directory = repository_root / "research/v2/evidence/final-micro-pilot"
    for line in (directory / "SHA256SUMS").read_text().splitlines():
        expected, name = line.split("  ", 1)
        assert hashlib.sha256((directory / name).read_bytes()).hexdigest() == expected
    checkpoint = json.loads((directory / "checkpoint.json").read_bytes())
    assert (
        checkpoint["fingerprint"]
        == "2bdafae611d50b25957359d80d7dc56a02c7e1a87f08116ccc54baa4547f6601"
    )
