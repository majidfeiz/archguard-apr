"""Deterministically build source-free V2.2 final publication artifacts."""

from __future__ import annotations

import csv
import hashlib
import io
import json
from pathlib import Path

PROTOCOL = "c33f2f79f5107bded529d92e30142846af30d313a6a27138d90a906f85819fb4"
CHECKPOINT = "2bdafae611d50b25957359d80d7dc56a02c7e1a87f08116ccc54baa4547f6601"


def canonical(value: object) -> bytes:
    return (json.dumps(value, sort_keys=True, separators=(",", ":")) + "\n").encode()


def signed(value: dict[str, object]) -> dict[str, object]:
    value["fingerprint"] = hashlib.sha256(canonical(value)).hexdigest()
    return value


def csv_bytes(rows: list[dict[str, object]], fields: list[str]) -> bytes:
    output = io.StringIO(newline="")
    writer = csv.DictWriter(output, fieldnames=fields, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return output.getvalue().encode()


def build(root: Path) -> dict[str, bytes]:
    evidence = root / "research/v2/evidence/final-micro-pilot"
    executions = [
        json.loads((evidence / f"execution-{n:02d}.json").read_bytes())
        for n in (1, 3, 4, 5, 6, 7, 8)
    ]
    rows: list[dict[str, object]] = []
    for execution in executions:
        identity = execution["identity"]
        rows.append(
            {
                "ordinal": identity["ordinal"],
                "task_id": identity["task_id"],
                "condition": identity["condition"],
                "outcome": execution["terminal_classification"],
                "response_state": execution["response_state"],
                "input_tokens": execution["input_tokens"],
                "output_tokens": execution["output_tokens"],
                "observed_cost_usd": execution["observed_cost_usd"],
            }
        )
    rows.insert(
        1,
        {
            "ordinal": 2,
            "task_id": "PySnooper-2",
            "condition": "GRAPH_ONLY",
            "outcome": "HISTORICAL_ATTRITION",
            "response_state": "UNKNOWN",
            "input_tokens": "UNKNOWN",
            "output_tokens": "UNKNOWN",
            "observed_cost_usd": "UNKNOWN",
        },
    )

    def summaries(key: str) -> list[dict[str, object]]:
        result = []
        for name in sorted({str(row[key]) for row in rows}):
            selected = [row for row in rows if row[key] == name]
            known = [row for row in selected if row["outcome"] != "HISTORICAL_ATTRITION"]
            result.append(
                {
                    key: name,
                    "completed": len(known),
                    "attrition": len(selected) - len(known),
                    "extraction_failure": sum(r["outcome"] == "EXTRACTION_FAILURE" for r in known),
                    "incomplete_response": sum(
                        r["outcome"] == "INCOMPLETE_RESPONSE" for r in known
                    ),
                    "input_tokens": sum(int(str(r["input_tokens"])) for r in known),
                    "output_tokens": sum(int(str(r["output_tokens"])) for r in known),
                    "known_observed_cost_usd": format(
                        sum(
                            (
                                __import__("decimal").Decimal(str(r["observed_cost_usd"]))
                                for r in known
                            ),
                            __import__("decimal").Decimal(),
                        ),
                        "f",
                    ),
                }
            )
        return result

    conditions = summaries("condition")
    tasks = summaries("task_id")
    limitations = [
        "only two tasks from one project",
        "one attrition out of eight planned ordinals",
        "zero valid patches",
        "two max-output incomplete responses",
        "five extraction failures",
        "no sandbox or architecture evaluation was reached",
        "GRAPH_ONLY is missing for PySnooper-2",
        "the historical unknown cost remains unknown",
    ]
    claims = [
        "no successful repairs were observed",
        "no valid patch reached validation",
        "no effectiveness advantage was observed",
        "no superiority or generalization claim is supported",
        "graph-bearing conditions used more input tokens and known cost",
        "response extraction and output completion dominated the outcomes",
    ]
    manifest = signed(
        {
            "schema": "archguard.v2-final-manifest/v1",
            "V2_MICRO_PILOT_STATUS": "COMPLETED_WITH_ATTRITION",
            "protocol_fingerprint": PROTOCOL,
            "checkpoint_fingerprint": CHECKPOINT,
            "planned_ordinals": 8,
            "provider_request_attempts": 8,
            "accepted_provider_calls": 7,
            "completed_scientific_executions": 7,
            "completed_ordinals": [1, 3, 4, 5, 6, 7, 8],
            "attrition_ordinals": [2],
            "remaining_calls": 0,
            "retries": 0,
            "fairness": "FAIR",
            "cleanup_complete": True,
            "exploratory_engineering_micro_pilot": True,
        }
    )
    reports = {
        "final-manifest.json": canonical(manifest),
        "execution-table.json": canonical(
            signed({"schema": "archguard.v2-execution-table/v1", "executions": rows})
        ),
        "condition-summary.json": canonical(
            signed({"schema": "archguard.v2-condition-summary/v1", "conditions": conditions})
        ),
        "task-summary.json": canonical(
            signed({"schema": "archguard.v2-task-summary/v1", "tasks": tasks})
        ),
        "token-cost-report.json": canonical(
            signed(
                {
                    "schema": "archguard.v2-token-cost/v1",
                    "input_tokens": 76121,
                    "output_tokens": 9186,
                    "observed_cost_usd": "0.3280925",
                    "historical_unknown_cost_reserve_usd": "0.1175",
                    "conservative_accounted_cost_usd": "0.4455925",
                    "reserved_cost_usd": "0",
                }
            )
        ),
        "attrition-report.json": canonical(
            signed(
                {
                    "schema": "archguard.v2-final-attrition/v1",
                    "attrition_ordinals": [2],
                    "classification": "HISTORICAL_INFRASTRUCTURE_ATTRITION",
                    "unknown_cost_preserved": True,
                }
            )
        ),
        "failure-taxonomy-report.json": canonical(
            signed(
                {
                    "schema": "archguard.v2-final-failures/v1",
                    "successful_repairs": 0,
                    "extraction_failures": 5,
                    "incomplete_responses": 2,
                    "infrastructure_attrition": 1,
                    "valid_patches": 0,
                }
            )
        ),
        "fairness-report.json": canonical(
            signed(
                {
                    "schema": "archguard.v2-final-fairness/v1",
                    "status": "FAIR",
                    "unintended_differences": [],
                }
            )
        ),
        "threats-to-validity.json": canonical(
            signed(
                {
                    "schema": "archguard.v2-threats/v1",
                    "limitations": limitations,
                    "inferential_significance_testing_performed": False,
                }
            )
        ),
        "descriptive-results.json": canonical(
            signed(
                {
                    "schema": "archguard.v2-descriptive-results/v1",
                    "study_type": "EXPLORATORY_ENGINEERING_MICRO_PILOT",
                    "claims": claims,
                    "conditions": conditions,
                }
            )
        ),
    }
    fields = [
        "ordinal",
        "task_id",
        "condition",
        "outcome",
        "response_state",
        "input_tokens",
        "output_tokens",
        "observed_cost_usd",
    ]
    reports["execution-table.csv"] = csv_bytes(rows, fields)
    reports["condition-summary.csv"] = csv_bytes(conditions, list(conditions[0]))
    reports["task-summary.csv"] = csv_bytes(tasks, list(tasks[0]))
    reports["descriptive-results.csv"] = csv_bytes(conditions, list(conditions[0]))
    return reports


if __name__ == "__main__":
    root = Path(__file__).resolve().parents[1]
    output = root / "research/v2/results/final"
    output.mkdir(parents=True, exist_ok=True)
    for name, raw in build(root).items():
        (output / name).write_bytes(raw)
